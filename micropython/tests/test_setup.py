import asyncio
import json
import time
import unittest

import harness

from devicelink.setup import (SETUP_CONNECTED_IDLE_MS, SETUP_IDLE_MS, SETUP_MAX_MS, SetupMode, SetupProtocol, authority,
	reply, strongest_networks)


def answer_for(case):
	return case['answer']


class Configured(SetupProtocol):
	def __init__(self, answers, **hooks):
		hello = answers['hello']
		info = {k: hello[k] for k in ('mac', 'public_key', 'algorithm', 'fw', 'board')}
		status = answers['status']
		super().__init__(info, ['api.example'],
			wifi_state=lambda: {'wifi': status['wifi'], 'ip': status['ip']},
			networks=lambda: answers['networks']['networks'],
			connect=lambda: None,
			online=lambda: self.online_answer,
			last_report=lambda: status['last_report'],
			check_in=lambda: answers['check_in']['started'],
			**hooks)
		self.answers = answers
		self.paired = False
		self.id = None
		self.online_answer = None
		self.saved = []

	def is_paired(self):
		return self.paired

	def settings_id(self):
		return self.id

	def save(self, staged):
		self.saved.append(dict(staged))


class SetupProtocolTests(unittest.TestCase):
	def setUp(self):
		self.cases = harness.cases()
		self.answers = {c['request']['op']: answer_for(c) for c in self.cases['setup']}
		self.changes, self.done = [], []
		self.protocol = Configured(self.answers, on_change=self.changes.append, on_done=lambda: self.done.append(True))

	def send(self, message):
		line = self.protocol.handle(json.dumps(message))
		self.assertTrue(line.endswith('\n'))
		self.assertEqual(line.count('\n'), 1)
		return json.loads(line)

	def test_handle_answers_every_frozen_message_exactly_as_recorded(self):
		for case in self.cases['setup']:
			op = case['request']['op']
			with self.subTest(op):
				if op == 'connect':
					self.protocol.online_answer = case['answer']['online']
				if op == 'status':
					self.protocol.paired = True
					self.protocol.id = case['answer']['settings_id']
					self.protocol.online_answer = case['answer']['online']
				self.assertEqual(self.send(case['request']), case['answer'])

	def test_handle_refuses_bad_wifi_in_the_recorded_shape(self):
		self.assertEqual(self.send({'op': 'wifi', 'ssid': ''}), self.cases['refused'])
		self.assertFalse(self.send({'op': 'wifi', 'ssid': 'x', 'password': 'p' * 64})['ok'])

	def test_handle_refuses_bad_url_and_adds_a_trailing_slash(self):
		self.assertFalse(self.send({'op': 'device_url', 'url': 'http://x/'})['ok'])
		self.send({'op': 'device_url', 'url': 'https://api.example/a'})
		self.assertEqual(self.protocol.staged['device_url'], 'https://api.example/a/')

	def test_handle_takes_only_an_allowed_host_for_device_url_in_any_case(self):
		recorded = self.cases['device_url']
		protocol = SetupProtocol({}, [h.upper() for h in recorded['allowed_hosts']])
		for url, kept in recorded['allowed']:
			with self.subTest(url):
				answer = json.loads(protocol.handle(json.dumps({'op': 'device_url', 'url': url})))
				self.assertEqual(answer, {'op': 'device_url', 'ok': True})
				self.assertEqual(protocol.staged['device_url'], kept)
		for case in recorded['refused']:
			with self.subTest(case['url']):
				protocol.discard()
				answer = json.loads(protocol.handle(json.dumps({'op': 'device_url', 'url': case['url']})))
				self.assertEqual(answer, {'op': 'device_url', 'ok': False, 'error': case['error']})
				self.assertNotIn('device_url', protocol.staged)

	def test_handle_refuses_every_device_url_for_no_allowed_hosts(self):
		protocol = SetupProtocol({}, [])
		answer = json.loads(protocol.handle(json.dumps({'op': 'device_url', 'url': 'https://api.example/'})))
		self.assertEqual(answer['error'], self.cases['device_url']['none_allowed_error'])
		self.assertEqual(protocol.staged, {})

	def test_authority_is_the_lower_cased_host_and_port(self):
		self.assertEqual(authority('https://API.Example:8443/a?b#c'), 'api.example:8443')
		self.assertEqual(authority('https://h?x'), 'h')
		self.assertEqual(authority('https://user@h/x'), 'user@h')

	def test_handle_answers_unknown_op_and_non_objects(self):
		self.assertEqual(self.send({'op': 'nope'}), {'op': 'nope', 'ok': False, 'error': 'unknown op'})
		self.assertEqual(json.loads(self.protocol.handle('[1]')), {'op': None, 'ok': False, 'error': 'not a JSON object'})
		self.assertEqual(json.loads(self.protocol.handle('{')), {'op': None, 'ok': False, 'error': 'not a JSON object'})

	def test_handle_refuses_connect_and_check_in_without_hooks(self):
		bare = SetupProtocol({'mac': 'm'}, [])
		for op in ('connect', 'check_in'):
			with self.subTest(op):
				self.assertFalse(json.loads(bare.handle(json.dumps({'op': op})))['ok'])

	def test_handle_reaches_a_product_op_added_by_a_subclass(self):
		class Product(Configured):
			def _op_reading(self, message):
				return {'reading': {'t': 1}}
		product = Product(self.answers)
		self.assertEqual(json.loads(product.handle('{"op": "reading"}'))['reading'], {'t': 1})

	def test_commit_saves_what_was_staged_then_forgets_it(self):
		self.send({'op': 'wifi', 'ssid': 'home', 'password': 'pw'})
		self.send({'op': 'device_url', 'url': 'https://api.example/'})
		self.assertEqual(self.changes, ['wifi', 'device_url'])
		self.protocol.commit()
		self.assertEqual(self.protocol.saved, [{'wifi': {'ssid': 'home', 'password': 'pw'}, 'device_url': 'https://api.example/'}])
		self.protocol.commit()
		self.assertEqual(len(self.protocol.saved), 1)

	def test_discard_drops_what_was_staged(self):
		self.send({'op': 'wifi', 'ssid': 'home', 'password': 'pw'})
		self.protocol.discard()
		self.protocol.commit()
		self.assertEqual(self.protocol.saved, [])

	def test_cancel_discards_and_finishes(self):
		self.send({'op': 'wifi', 'ssid': 'home', 'password': 'pw'})
		self.send({'op': 'cancel'})
		self.assertTrue(self.protocol.cancelled)
		self.assertEqual(self.protocol.staged, {})
		self.assertEqual(self.done, [True])

	def test_is_paired_settings_id_and_save_default_to_a_new_device(self):
		bare = SetupProtocol({}, [])
		self.assertFalse(bare.is_paired())
		self.assertIsNone(bare.settings_id())
		self.assertIsNone(bare.save({'a': 1}))
		self.assertEqual(json.loads(bare.handle('{"op": "status"}'))['wifi'], 'no credentials')

	def test_settings_id_is_answered_in_hello_and_status(self):
		self.protocol.id = 'S'
		self.assertEqual(self.send({'op': 'hello'})['settings_id'], 'S')
		self.assertEqual(self.send({'op': 'status'})['settings_id'], 'S')

	def test_save_is_only_called_by_commit_with_something_staged(self):
		self.protocol.commit()
		self.assertEqual(self.protocol.saved, [])

	def test_changed_tells_the_listener_and_is_quiet_without_one(self):
		self.protocol.changed('x')
		self.assertEqual(self.changes, ['x'])
		SetupProtocol({}, []).changed('x')


class HelperTests(unittest.TestCase):
	def test_strongest_networks_keeps_the_strongest_of_each_name_and_drops_hidden_and_unreadable(self):
		found = [
			(b'home', b'', 6, -70, 3, False),
			(b'home', b'', 1, -48, 3, False),
			(b'cafe', b'', 11, -60, 0, False),
			(b'', b'', 3, -40, 3, True),
			(b'\xff\xfe', b'', 4, -30, 3, False),
			(b'DIRECT-printer', b'', 4, -20, 3, False),
			(b'[LG_Washer]e670', b'', 4, -20, 3, False),
		]
		self.assertEqual(strongest_networks(found), [
			{'ssid': 'home', 'rssi': -48, 'open': False},
			{'ssid': 'cafe', 'rssi': -60, 'open': True},
		])
		self.assertEqual(len(strongest_networks([(b'n%d' % i, b'', 1, -i, 3, False) for i in range(20)])), 12)

	def test_reply_is_one_json_line_with_op_ok_and_error(self):
		self.assertEqual(reply('x', a=1), '{"op": "x", "ok": true, "a": 1}\n')
		self.assertEqual(json.loads(reply('x', error='bad')), {'op': 'x', 'ok': False, 'error': 'bad'})


class FakePeripheral:
	def __init__(self):
		self.is_connected = False
		self.sent = []
		self.disconnected = False

	async def run(self):
		await asyncio.sleep(3600)

	def send(self, line):
		self.sent.append(line)

	def disconnect(self):
		self.disconnected = True


class FakeAction:
	def __init__(self):
		self.offs = 0

	def off(self):
		self.offs += 1


class SetupModeTests(unittest.TestCase):
	def test_run_ends_at_done_and_answers_each_line(self):
		protocol = SetupProtocol({'mac': 'm'}, [])
		peripheral = FakePeripheral()
		light = FakeAction()
		mode = SetupMode('Device 00a7', protocol, advertising_action=light, peripheral=peripheral)

		async def go():
			task = asyncio.ensure_future(mode.run(idle_ms=5000))
			await asyncio.sleep(0.05)
			peripheral.is_connected = True
			mode.line('{"op": "hello"}')
			mode.line('{"op": "done"}')
			return await task

		self.assertTrue(asyncio.run(go()))
		self.assertEqual(json.loads(peripheral.sent[0])['mac'], 'm')
		self.assertTrue(peripheral.disconnected)
		self.assertEqual(light.offs, 1)
		self.assertIsNone(protocol.on_done)

	def test_run_times_out_when_nobody_connects(self):
		mode = SetupMode('Device 00a7', SetupProtocol({}, []), peripheral=FakePeripheral())
		self.assertFalse(asyncio.run(mode.run(idle_ms=50, max_ms=1000)))

	def quiet_run(self, connected):
		peripheral = FakePeripheral()
		mode = SetupMode('Device 00a7', SetupProtocol({'mac': 'm'}, []), peripheral=peripheral)

		async def go():
			task = asyncio.ensure_future(mode.run(idle_ms=200, max_ms=8000, connected_idle_ms=1500))
			await asyncio.sleep(0.05)
			peripheral.is_connected = connected
			mode.line('{"op": "hello"}')
			started = time.ticks_ms()
			finished = await task
			return finished, time.ticks_diff(time.ticks_ms(), started)

		finished, took = asyncio.run(go())
		self.assertFalse(finished)
		self.assertTrue(peripheral.disconnected)
		return took

	def test_run_ends_after_the_idle_time_once_nobody_is_connected(self):
		self.assertLess(self.quiet_run(connected=False), 1200)

	def test_a_connected_quiet_phone_holds_it_only_for_the_connected_idle_time(self):
		took = self.quiet_run(connected=True)
		self.assertGreaterEqual(took, 1450)
		self.assertLess(took, 4000)

	def test_timings_match_the_conformance_cases(self):
		timing = harness.cases()['setup_timing_s']
		self.assertEqual((SETUP_IDLE_MS, SETUP_CONNECTED_IDLE_MS, SETUP_MAX_MS),
			(timing['idle'] * 1000, timing['connected_idle'] * 1000, timing['max'] * 1000))

	def test_allowed_hosts_must_be_a_list_not_one_string(self):
		with self.assertRaises(TypeError):
			SetupProtocol({}, 'api.example.com')

	def test_device_url_with_a_host_that_hides_another_is_refused(self):
		protocol = SetupProtocol({}, ['api.example'])
		for url in ('https://api.example?@evil.com/', 'https://api.example#@evil.com/', 'https://user@api.example/',
				'https://api.example\\@evil.com/'):
			with self.subTest(url):
				answer = json.loads(protocol.handle(json.dumps({'op': 'device_url', 'url': url})))
				self.assertFalse(answer['ok'])
				self.assertNotIn('device_url', protocol.staged)

	def test_messages_keep_it_open_past_the_idle_time(self):
		peripheral = FakePeripheral()
		mode = SetupMode('Device 00a7', SetupProtocol({'mac': 'm'}, []), peripheral=peripheral)

		async def go():
			task = asyncio.ensure_future(mode.run(idle_ms=200, max_ms=5000))
			for _ in range(6):
				await asyncio.sleep(0.1)
				mode.line('{"op": "status"}')
			self.assertFalse(task.done())
			mode.line('{"op": "done"}')
			return await task

		self.assertTrue(asyncio.run(go()))

	def test_line_hands_a_message_to_the_protocol(self):
		peripheral = FakePeripheral()
		mode = SetupMode('n', SetupProtocol({'mac': 'm'}, []), peripheral=peripheral)
		mode.line('{"op": "nope"}')
		self.assertFalse(json.loads(peripheral.sent[0])['ok'])


if __name__ == '__main__':
	unittest.main()

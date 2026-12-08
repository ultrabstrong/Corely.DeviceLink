library;

import 'dart:async';
import 'dart:convert';

abstract class SetupLink {
  Future<void> send(String line);

  Stream<String> get lines;

  Future<void> close();
}

class LineAssembler {
  final _pending = <int>[];

  List<String> add(List<int> bytes) {
    final lines = <String>[];
    for (final b in bytes) {
      if (b == 0x0a || b == 0x0d) {
        if (_pending.isNotEmpty) lines.add(utf8.decode(_pending, allowMalformed: true));
        _pending.clear();
      } else {
        _pending.add(b);
      }
    }
    return lines;
  }
}

enum SetupFailure { unreachable, refused, silent, closed, badReply }

class SetupException implements Exception {
  const SetupException(this.failure, this.op, this.message);
  final SetupFailure failure;
  final String op;
  final String message;
  @override
  String toString() => '$op: $message';
}

class Hello {
  const Hello({
    required this.mac,
    required this.publicKey,
    required this.algorithm,
    required this.fw,
    required this.board,
    required this.paired,
    this.settingsId,
    this.challenge,
  });

  final String mac;
  final String publicKey;
  final String algorithm;
  final String fw;
  final String board;
  final bool paired;
  final String? settingsId;
  final String? challenge;

  bool get needsNearbyPass => challenge != null;

  static Hello fromJson(Map<String, Object?> json) => Hello(
        mac: json['mac'] as String,
        publicKey: json['public_key'] as String,
        algorithm: json['algorithm'] as String,
        fw: json['fw'] as String,
        board: json['board'] as String,
        paired: json['paired'] == true,
        settingsId: json['settings_id'] as String?,
        challenge: json['challenge'] as String?,
      );
}

class WifiNetwork {
  const WifiNetwork(this.ssid, this.rssi, {this.open = false});
  final String ssid;
  final int rssi;
  final bool open;

  static List<WifiNetwork> listFromJson(Object? json) => [
        for (final n in (json as List?) ?? const [])
          if (n is Map && n['ssid'] is String && n['rssi'] is int)
            WifiNetwork(n['ssid'] as String, n['rssi'] as int, open: n['open'] == true),
      ];
}

class OnlineStep {
  const OnlineStep(this.step, {this.reason, this.error});
  final String step;
  final String? reason;
  final String? error;

  bool get done => step == 'done';

  bool get failed => step == 'failed';

  static OnlineStep? fromJson(Object? json) =>
      json is Map && json['step'] is String
          ? OnlineStep(json['step'] as String, reason: json['reason'] as String?, error: json['error'] as String?)
          : null;
}

class SetupStatus {
  const SetupStatus(
      {required this.wifi, this.ip, required this.paired, this.settingsId, this.lastReportStatus, this.online});
  final String wifi;
  final String? ip;
  final bool paired;
  final String? settingsId;
  final int? lastReportStatus;
  final OnlineStep? online;

  bool get joined => wifi == 'joined';

  static SetupStatus fromJson(Map<String, Object?> json) {
    final last = json['last_report'];
    return SetupStatus(
      wifi: (json['wifi'] as String?) ?? 'unknown',
      ip: json['ip'] as String?,
      paired: json['paired'] == true,
      settingsId: json['settings_id'] as String?,
      lastReportStatus: last is Map<String, Object?> ? last['status'] as int? : null,
      online: OnlineStep.fromJson(json['online']),
    );
  }
}

class SetupClient {
  SetupClient(this.link,
      {this.timeout = const Duration(seconds: 10), this.keepAlive = const Duration(seconds: 20)}) {
    final every = keepAlive;
    if (every != null && every >= longestKeepAlive) {
      throw ArgumentError.value(every, 'keepAlive', 'must be under $longestKeepAlive, or the device ends setup mode');
    }
    _subscription = link.lines.listen(_onLine, onDone: _stopKeepAlive);
    _scheduleKeepAlive();
  }

  static const longestKeepAlive = Duration(seconds: 30);

  final SetupLink link;
  final Duration timeout;
  final Duration? keepAlive;
  late final StreamSubscription<String> _subscription;
  Timer? _keepAlive;
  bool _stopped = false;
  final _waiting = <_Waiting>[];
  static final Map<String, Object?> _silence = {};

  void _scheduleKeepAlive() {
    final every = keepAlive;
    _keepAlive?.cancel();
    if (every == null || _stopped) return;
    _keepAlive = Timer(every, () {
      if (_waiting.isEmpty) {
        unawaited(request('status').then((_) {}, onError: (Object _) {}));
      } else {
        _scheduleKeepAlive();
      }
    });
  }

  void _stopKeepAlive() {
    _stopped = true;
    _keepAlive?.cancel();
  }

  void _onLine(String line) {
    Map<String, Object?>? reply;
    try {
      final decoded = jsonDecode(line);
      if (decoded is Map<String, Object?>) reply = decoded;
    } on FormatException {
      reply = null;
    }
    if (reply == null) return;
    final op = reply['op'];
    final index = op == null && reply['ok'] == false && _waiting.isNotEmpty
        ? 0
        : _waiting.indexWhere((w) => w.op == op);
    if (index < 0) return;
    _waiting.removeAt(index).completer.complete(reply);
  }

  Future<Map<String, Object?>> request(String op, [Map<String, Object?> fields = const {}]) async {
    final waiting = _Waiting(op);
    final completer = waiting.completer;
    _waiting.add(waiting);
    _scheduleKeepAlive();
    try {
      await link.send(jsonEncode({'op': op, ...fields})).timeout(timeout);
    } on TimeoutException {
      _waiting.remove(waiting);
      throw SetupException(SetupFailure.silent, op, 'the device stopped taking messages');
    } on Exception catch (e) {
      _waiting.remove(waiting);
      throw SetupException(SetupFailure.closed, op, 'the link failed: $e');
    }
    final reply = await completer.future.timeout(timeout, onTimeout: () {
      _waiting.remove(waiting);
      return _silence;
    });
    if (reply == null) throw SetupException(SetupFailure.closed, op, 'the link was closed');
    if (identical(reply, _silence)) throw SetupException(SetupFailure.silent, op, 'the device did not answer');
    if (reply['ok'] != true) {
      throw SetupException(SetupFailure.refused, op, (reply['error'] as String?) ?? 'refused');
    }
    return reply;
  }

  Future<T> ask<T>(String op, Map<String, Object?> fields, T Function(Map<String, Object?> reply) read) async {
    final reply = await request(op, fields);
    try {
      return read(reply);
    } on TypeError {
      throw SetupException(SetupFailure.badReply, op, 'the device answered in a shape this app does not know');
    }
  }

  Future<Hello> hello() => ask('hello', const {}, Hello.fromJson);

  Future<List<WifiNetwork>> networks() => ask('networks', const {}, (r) => WifiNetwork.listFromJson(r['networks']));

  Future<void> wifi(String ssid, String password) => ask('wifi', {'ssid': ssid, 'password': password}, (_) {});

  Future<void> deviceUrl(String url) => ask('device_url', {'url': url}, (_) {});

  Future<OnlineStep?> connect() => ask('connect', const {}, (r) => OnlineStep.fromJson(r['online']));

  Future<SetupStatus> status() => ask('status', const {}, SetupStatus.fromJson);

  Future<bool> checkIn() => ask('check_in', const {}, (r) => r['started'] == true);

  Future<void> done() => ask('done', const {}, (_) {});

  Future<void> cancel() => ask('cancel', const {}, (_) {});

  Future<void> nearby(NearbyPass pass) => ask('nearby', {'pass': pass.toJson()}, (_) {});

  Future<void> close() async {
    _stopKeepAlive();
    for (final waiting in _waiting) {
      if (!waiting.completer.isCompleted) waiting.completer.complete(null);
    }
    _waiting.clear();
    try {
      await link.close().timeout(const Duration(seconds: 5));
    } finally {
      unawaited(_subscription.cancel());
    }
  }
}

class _Waiting {
  _Waiting(this.op);

  final String op;
  final completer = Completer<Map<String, Object?>?>();
}

class NearbyPass {
  const NearbyPass({required this.mac, required this.challenge, required this.expires, required this.signature});

  final String mac;
  final String challenge;
  final int expires;
  final String signature;

  static NearbyPass fromJson(Map<String, Object?> json) => NearbyPass(
        mac: json['mac'] as String,
        challenge: json['challenge'] as String,
        expires: json['expires'] as int,
        signature: json['signature'] as String,
      );

  Map<String, Object?> toJson() => {'mac': mac, 'challenge': challenge, 'expires': expires, 'signature': signature};
}

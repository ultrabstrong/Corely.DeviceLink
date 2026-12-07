namespace Corely.DeviceLink.Requests;

public sealed record DeviceLinkHeaders(string Prefix)
{
    public string Time => $"{Prefix}-Time";
    public string Signature => $"{Prefix}-Signature";
    public string SettingsId => $"{Prefix}-Settings-Id";
    public string Firmware => $"{Prefix}-Firmware";

    public IReadOnlyList<string> RequestNames => [Time, Signature, SettingsId, Firmware];

    public IReadOnlyList<string> AnswerNames => [SettingsId, Firmware];
}

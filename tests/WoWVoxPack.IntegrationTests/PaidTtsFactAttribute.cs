namespace WoWVoxPack.IntegrationTests;

/// <summary>
/// A fact that calls the billed Google Text-to-Speech API. Skipped unless
/// WOWVOXPACK_RUN_PAID_TTS_TESTS is 1, so having credentials on the machine is not enough.
/// </summary>
public sealed class PaidTtsFactAttribute : FactAttribute
{
    public const string Variable = "WOWVOXPACK_RUN_PAID_TTS_TESTS";

    public PaidTtsFactAttribute()
    {
        if (Environment.GetEnvironmentVariable(Variable) != "1")
        {
            Skip = $"Calls the paid Google TTS API; set {Variable}=1 to run";
        }
    }
}

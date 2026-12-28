using System.Runtime.CompilerServices;

namespace WoWVoxPack.IntegrationTests;

/// <summary>
/// A fact that calls the billed Google Text-to-Speech API. Skipped unless
/// WOWVOXPACK_RUN_PAID_TTS_TESTS is 1, so having credentials on the machine is not enough.
/// </summary>
public sealed class PaidTtsFactAttribute : FactAttribute
{
    public const string Variable = "WOWVOXPACK_RUN_PAID_TTS_TESTS";

    public PaidTtsFactAttribute(
        [CallerFilePath] string? sourceFilePath = null,
        [CallerLineNumber] int sourceLineNumber = -1)
        : base(sourceFilePath, sourceLineNumber)
    {
        if (Environment.GetEnvironmentVariable(Variable) != "1")
        {
            Skip = $"Calls the paid Google TTS API; set {Variable}=1 to run";
        }
    }
}

using System.Threading.RateLimiting;

using Google.Cloud.TextToSpeech.V1;
using Google.Protobuf;

using Microsoft.Extensions.Logging;

namespace WoWVoxPack.TTS;

public sealed class GoogleTtsClient(ILogger<GoogleTtsClient> logger, TextToSpeechClient client)
    : IDisposable, IAsyncDisposable
{
    private readonly TokenBucketRateLimiter _rateLimiter = new(new TokenBucketRateLimiterOptions
    {
        AutoReplenishment = true,
        QueueLimit = 50_000,
        TokenLimit = 400,
        ReplenishmentPeriod = TimeSpan.FromSeconds(1),
        TokensPerPeriod = 7,
        QueueProcessingOrder = QueueProcessingOrder.OldestFirst
    });

    /// <summary>Renders the input as 16-bit PCM WAV with the voice, rate and pitch in the settings.</summary>
    public async Task<ByteString> SynthesizeAsync(SynthesisInput input, TtsSettings settings,
        CancellationToken cancellationToken = default)
    {
        using RateLimitLease limit = await _rateLimiter.AcquireAsync(1, cancellationToken);
        if (input.InputSourceCase == SynthesisInput.InputSourceOneofCase.Ssml)
        {
            logger.LogInformation("Synthesizing SSML: {Ssml}", input.Ssml);
        }
        else
        {
            logger.LogInformation("Synthesizing text: {Text}", input.Text);
        }

        SynthesizeSpeechResponse? result = await client.SynthesizeSpeechAsync(
            new SynthesizeSpeechRequest
            {
                Input = input,
                Voice = new VoiceSelectionParams
                {
                    LanguageCode = settings.LanguageCode,
                    Name = settings.Voice!.Value.GetVoiceName()
                },
                AudioConfig = new AudioConfig
                {
                    AudioEncoding = AudioEncoding.Linear16,
                    EffectsProfileId = { "headphone-class-device" },
                    SpeakingRate = settings.SpeakingRate,
                    SampleRateHertz = settings.SampleRateHertz,
                    Pitch = settings.Pitch
                }
            }, cancellationToken).ConfigureAwait(false);

        if (result.AudioContent is null)
        {
            throw new Exception("No audio content returned from Google Cloud Text-to-Speech API.");
        }

        return result.AudioContent;
    }

    public void Dispose()
    {
        _rateLimiter.Dispose();
    }

    public async ValueTask DisposeAsync()
    {
        await _rateLimiter.DisposeAsync();
    }
}

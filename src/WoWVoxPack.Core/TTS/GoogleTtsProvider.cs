using Google.Cloud.TextToSpeech.V1;
using Google.Protobuf;

namespace WoWVoxPack.TTS;

public class GoogleTtsProvider(GoogleTtsClient client) : ITtsProvider
{
    private GoogleTtsClient Client { get; } = client;

    public async Task<TtsResponse> GetAudioContentAsync(SoundFile soundFile, TtsSettings settings,
        CancellationToken cancellationToken = default)
    {
        ByteString audioContent = await Client.SynthesizeAsync(ToInput(soundFile), settings, cancellationToken)
            .ConfigureAwait(false);

        // The client always asks for LINEAR16, which Google returns as WAV.
        return new TtsResponse(audioContent.ToByteArray(), AudioFormat.Wav);
    }

    /// <summary>
    /// SSML wins when a sound has both. Google matches each pronunciation's phrase against the
    /// input and applies the IPA to it. The docs require an exact match and forbid the phrase
    /// sitting inside a phoneme tag, which is why anything carrying a pronunciation is sent as
    /// plain text rather than SSML. en-US only.
    /// </summary>
    private static SynthesisInput ToInput(SoundFile soundFile)
    {
        SynthesisInput input = soundFile switch
        {
            { Ssml: { } ssml } => new SynthesisInput { Ssml = ssml },
            { Text: { } text } => new SynthesisInput { Text = text },
            _ => throw new ArgumentException("SoundFile must have either SSML or Text")
        };

        if (soundFile.Pronunciations is { Count: > 0 } pronunciations)
        {
            input.CustomPronunciations = new CustomPronunciations();
            foreach (Pronunciation pronunciation in pronunciations)
            {
                input.CustomPronunciations.Pronunciations.Add(new CustomPronunciationParams
                {
                    Phrase = pronunciation.Phrase,
                    PhoneticEncoding = CustomPronunciationParams.Types.PhoneticEncoding.Ipa,
                    Pronunciation = pronunciation.Ipa
                });
            }
        }

        return input;
    }
}

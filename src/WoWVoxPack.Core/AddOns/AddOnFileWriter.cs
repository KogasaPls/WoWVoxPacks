namespace WoWVoxPack.AddOns;

public static class AddOnFileWriter
{
    public static async Task WriteAllFilesAsync(AddOn addOn, CancellationToken cancellationToken = default)
    {
        Directory.CreateDirectory(addOn.AddOnDirectory);

        await WriteTocFileAsync(addOn, cancellationToken).ConfigureAwait(false);
        await WriteAddOnFilesAsync(addOn, cancellationToken).ConfigureAwait(false);
    }

    private static async Task WriteTocFileAsync(AddOn addOn, CancellationToken cancellationToken)
    {
        string tocFilePath = Path.Combine(addOn.AddOnDirectory, addOn.TocFileName);
        await File.WriteAllTextAsync(tocFilePath, AddOnTocFile.Render(addOn), cancellationToken);
    }

    private static async Task WriteAddOnFilesAsync(AddOn addOn, CancellationToken cancellationToken)
    {
        // One at a time: a template that throws must not leave an earlier write still running.
        foreach (string fileName in addOn.Files)
        {
            string content = addOn.GetFileContent(fileName);
            string path = Path.Combine(addOn.AddOnDirectory, fileName);
            await File.WriteAllTextAsync(path, content, cancellationToken).ConfigureAwait(false);
        }
    }
}

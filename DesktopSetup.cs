using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Windows.Forms;

// A per-user bootstrapper. All application files come from the embedded release.
internal static class DesktopSetup
{
    static int Run(string root, bool verify)
    {
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("desktop.zip"))
        using (var zip = new ZipArchive(stream, ZipArchiveMode.Read)) {
            if (zip.GetEntry("meetings/app.py") == null || zip.GetEntry("Setup-Desktop.cmd") == null)
                throw new InvalidDataException("Incomplete release");
            foreach (var item in zip.Entries) {
                if (verify) {
                    using (var source = item.Open()) source.CopyTo(Stream.Null);
                } else {
                    string path = Path.GetFullPath(Path.Combine(root, item.FullName));
                    if (!path.StartsWith(root + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase))
                        throw new InvalidDataException("Unexpected file name");
                    Directory.CreateDirectory(Path.GetDirectoryName(path));
                    item.ExtractToFile(path);
                }
            }
        }
        if (verify) return 0;
        var setup = new ProcessStartInfo(Path.Combine(Environment.SystemDirectory, "cmd.exe"),
                                         "/d /c Setup-Desktop.cmd installer");
        setup.WorkingDirectory = root;
        setup.UseShellExecute = false;
        using (var process = Process.Start(setup)) {
            process.WaitForExit();
            if (process.ExitCode != 0) throw new Exception("Dependency setup failed. Check Python 3.13 x64 and your connection. Retry Setup-Desktop.cmd in " + root);
        }
        string menu = Environment.GetFolderPath(Environment.SpecialFolder.Programs);
        dynamic shell = Activator.CreateInstance(Type.GetTypeFromProgID("WScript.Shell"));
        dynamic shortcut = shell.CreateShortcut(Path.Combine(menu, "Momento Desktop.lnk"));
        shortcut.TargetPath = Path.Combine(root, "Momento-Meetings.cmd");
        shortcut.WorkingDirectory = root;
        shortcut.IconLocation = Path.Combine(root, "brand", "momento.ico");
        shortcut.Save();
        MessageBox.Show("Installed. Open Momento Desktop from Start. Your data stays in the Momento data folder.", "Momento");
        return 0;
    }

    [STAThread]
    static int Main(string[] args)
    {
        bool verify = args.Length == 1 && args[0] == "--verify";
        try {
            if (verify) return Run(null, true);
            string baseDir = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Momento");
            string root = Path.Combine(baseDir, "versions", "1.0.0-rc.10-" + DateTime.Now.ToString("yyyyMMdd-HHmmss"));
            if (MessageBox.Show("Install Momento for this account? If Python 3.13 x64 is missing, setup can offer to install it with WinGet. Setup downloads packages, FFmpeg, two Whisper models and WeSpeaker and MiniLM models. Existing portable captures stay in their original folder.\n\n" + root, "Momento Desktop", MessageBoxButtons.YesNo) != DialogResult.Yes) return 0;
            Directory.CreateDirectory(root);
            File.WriteAllText(Path.Combine(root, "installed.flag"), "1.0.0-rc.10");
            return Run(root, false);
        } catch (Exception ex) {
            if (!verify) MessageBox.Show(ex.Message, "Momento setup");
            return 1;
        }
    }
}

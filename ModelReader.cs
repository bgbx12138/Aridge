// Read-only observer. No window activation, input injection or chat text.
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows.Automation;
using System.Text.RegularExpressions;

class ModelReader {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out int pid);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);

    // Keep the pipe ASCII. An unrecognized selection must invalidate the old tier.
    internal static string ModelLabel(string name) {
        if (String.IsNullOrEmpty(name)) return null;
        var prefix = Regex.Match(name, @"^(?:Select model, current:|选择模型[，,]\s*当前[：:])\s*");
        if (!prefix.Success) return null;
        // Busy composers append a hint about the next turn. Chinese UI can
        // still use a Latin full stop. Do not split decimal model versions.
        string label = Regex.Split(name.Substring(prefix.Length),
            @"[.。]\s*(?:适用于|Applies to\b)")[0].Trim();
        var tier = Regex.Match(label, @"\s+(低|中|中等|高|极高|超高)$");
        if (tier.Success) {
            string suffix;
            switch (tier.Groups[1].Value) {
                case "低": suffix = "Low"; break;
                case "中": case "中等": suffix = "Medium"; break;
                case "高": suffix = "High"; break;
                case "极高": case "超高": suffix = "Extra High"; break;
                default: return "?";
            }
            label = label.Substring(0, tier.Index) + " " + suffix;
        }
        return Regex.IsMatch(label, @"^[A-Za-z0-9 +.-]{1,80}$") ? label : "?";
    }

    static string Conversation(AutomationElement doc) {
        object value;
        if (!doc.TryGetCurrentPattern(ValuePattern.Pattern, out value)) return "";
        return Regex.Match(((ValuePattern)value).Current.Value,
            @"^http://127\.0\.0\.1:\d+/c/([a-f0-9-]{36})(?:[?#/]|$)").Groups[1].Value;
    }

    static bool IsClient(IntPtr h, string exe) {
        if (h == IntPtr.Zero || !IsWindowVisible(h) || IsIconic(h)) return false;
        int pid;
        GetWindowThreadProcessId(h, out pid);
        if (pid == 0) return false;
        using (var app = Process.GetProcessById(pid)) {
            return String.Equals(app.ProcessName,"Antigravity",StringComparison.OrdinalIgnoreCase)
                && String.Equals(app.MainModule.FileName,exe,StringComparison.OrdinalIgnoreCase);
        }
    }

    // A sidecar restart can occur while the selected conversation is still visible.
    static IntPtr StartupWindow(string exe) {
        IntPtr result = IntPtr.Zero;
        foreach (var app in Process.GetProcessesByName("Antigravity")) {
            using (app) {
                var h = app.MainWindowHandle;
                if (!IsClient(h, exe)) continue;
                if (result != IntPtr.Zero) return IntPtr.Zero;
                result = h;
            }
        }
        return result;
    }

    static string Read(string exe, bool startup) {
        IntPtr foreground = GetForegroundWindow();
        IntPtr h = foreground;
        if (!IsClient(h, exe)) {
            if (!startup) return null;
            h = StartupWindow(exe);
            if (h == IntPtr.Zero) return null;
        }
        var root = AutomationElement.FromHandle(h);
        var docs = root.FindAll(TreeScope.Descendants,
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Document));
        string result = null;
        foreach (AutomationElement doc in docs) {
            if (doc.Current.IsOffscreen) continue;
            string id = Conversation(doc);
            if (id.Length == 0) continue;
            var cache = new CacheRequest();
            cache.Add(AutomationElement.NameProperty);
            cache.Add(AutomationElement.IsOffscreenProperty);
            AutomationElementCollection buttons;
            using (cache.Activate())
                buttons = doc.FindAll(TreeScope.Descendants,
                    new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Button));
            foreach (AutomationElement button in buttons) {
                if (button.Cached.IsOffscreen) continue;
                string label = ModelLabel(button.Cached.Name);
                if (label == null) continue;
                if (result != null || Conversation(doc) != id) return null;
                result = id + "\t" + label;
            }
        }
        return foreground == GetForegroundWindow() && IsClient(h, exe) ? result : null;
    }
    [MTAThread]
    static void Main(string[] args) {
        using (var parent = Process.GetProcessById(int.Parse(args[0]))) {
            string prev = null, sent = null;
            int refresh = 0;
            int startupSamples = 5;
            while (!parent.WaitForExit(200)) {
                string item;
                bool startup = startupSamples > 0;
                if (startup) startupSamples--;
                try { item = Read(args[1], startup); }
                catch (Exception) { item = null; }
                if (item == null) sent = null;
                if (item != null && item == prev && (item != sent || ++refresh >= 15)) {
                    Console.WriteLine(item);
                    sent = item;
                    refresh = 0;
                }
                prev = item;
            }
        }
    }
}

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
    static string Conversation(AutomationElement doc) {
        var value = (ValuePattern)doc.GetCurrentPattern(ValuePattern.Pattern);
        return Regex.Match(value.Current.Value,
            @"^http://127\.0\.0\.1:\d+/c/([a-f0-9-]{36})(?:[?#/]|$)").Groups[1].Value;
    }
    static string Read(string exe) {
        IntPtr h = GetForegroundWindow();
        int pid;
        GetWindowThreadProcessId(h, out pid);
        if (pid == 0) return null;
        using (var app = Process.GetProcessById(pid)) {
            if (!String.Equals(app.ProcessName,"Antigravity",StringComparison.OrdinalIgnoreCase)
                || !String.Equals(app.MainModule.FileName,exe,StringComparison.OrdinalIgnoreCase)) return null;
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
                string name = button.Cached.Name;
                const string prefix = "Select model, current: ";
                if (!name.StartsWith(prefix,StringComparison.Ordinal) || button.Cached.IsOffscreen) continue;
                if (result != null || Conversation(doc) != id) return null;
                string label = name.Substring(prefix.Length).Split(new string[]{". Applies to "}, StringSplitOptions.None)[0].Trim();
                result = id + "\t" + (Regex.IsMatch(label, @"^[A-Za-z0-9 +.-]{1,80}$") ? label : "?");
            }
        }
        return h == GetForegroundWindow() ? result : null;
    }
    [MTAThread]
    static void Main(string[] args) {
        using (var parent = Process.GetProcessById(int.Parse(args[0]))) {
            string prev = null, sent = null;
            int refresh = 0;
            while (!parent.WaitForExit(200)) {
                string item;
                try { item = Read(args[1]); }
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

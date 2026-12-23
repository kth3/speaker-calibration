// SPDX-License-Identifier: MPL-2.0
using System;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;

using System.Threading;
using System.Windows.Forms;
using Timer = System.Windows.Forms.Timer;

sealed class ErisEQ : Form
{
    [DllImport("user32.dll", SetLastError = true)]
    static extern bool RegisterHotKey(IntPtr h, int id, uint mods, uint key);
    [DllImport("user32.dll")]
    static extern bool UnregisterHotKey(IntPtr h, int id);
    [DllImport("user32.dll")]
    static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")]
    static extern bool SetWindowPos(IntPtr h, IntPtr z, int x, int y, int w, int ht, uint flags);
    static string home = AppDomain.CurrentDomain.BaseDirectory;
    static string config = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.ProgramFiles),
                                        "EqualizerAPO", "config", "config.txt");
    static Profile profile;
    // Google Material Icons Round, Apache 2.0. Tinted and resized for the tray.
    [DllImport("user32.dll")]
    static extern bool DestroyIcon(IntPtr h);
    Timer timer = new Timer();
    NotifyIcon tray = new NotifyIcon();
    ContextMenuStrip menu = new ContextMenuStrip();
    bool registered;
    int mode = 2;
    float scale;
    readonly Color panel = Color.FromArgb(27, 29, 34), edge = Color.FromArgb(59, 63, 71),
                   ink = Color.FromArgb(243, 245, 249), muted = Color.FromArgb(173, 181, 195);
    readonly Color[] tones = { Color.FromArgb(210, 216, 228), Color.FromArgb(84, 227, 189),
                               Color.FromArgb(255, 153, 126) };
    readonly string[] names = { "headset", "speaker", "error_outline", "info", "power_settings_new" };
    readonly Icon[] icons = new Icon[3];
    readonly Bitmap[] images = new Bitmap[5];
    Font title, body, small;
    int D(int x)
    {
        return (int)Math.Round(x * scale);
    }
    [DllImport("dwmapi.dll")]
    static extern int DwmSetWindowAttribute(IntPtr h, int a, ref int v, int n);
    static void RoundWindow(IntPtr h)
    {
        int v = 2;
        DwmSetWindowAttribute(h, 33, ref v, 4);
    }
    protected override bool ShowWithoutActivation
    {
        get {
            return true;
        }
    }
    protected override CreateParams CreateParams
    {
        get {
            var c = base.CreateParams;
            c.ExStyle |= 0x08000080 | 0x20;
            return c;
        }
    }
    void TextAt(Graphics g, string t, Font f, Color c, int x, int y, int w, int h, bool right = false)
    {
        TextRenderer.DrawText(g, t, f, new Rectangle(D(x), D(y), D(w), D(h)), c,
                              TextFormatFlags.VerticalCenter | TextFormatFlags.SingleLine | TextFormatFlags.NoPadding |
                                  (right ? TextFormatFlags.Right : TextFormatFlags.Left));
    }
    void Glyph(Graphics g, int i, int x, int y, int size)
    {
        g.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
        g.PixelOffsetMode = System.Drawing.Drawing2D.PixelOffsetMode.HighQuality;
        g.DrawImage(images[i], new Rectangle(D(x), D(y), D(size), D(size)));
    }
    string Caption
    {
        get {
            return mode == 1 ? "스피커 보정 적용" : mode == 0 ? "이어폰 · 보정 해제" : "설정 확인 필요";
        }
    }
    void Header(Graphics g)
    {
        g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
        using (var b = new SolidBrush(Color.FromArgb(24, tones[mode]))) g.FillEllipse(b, D(16), D(16), D(44), D(44));
        Glyph(g, mode, 24, 24, 28);
        TextAt(g, "Eris EQ", title, ink, 74, 14, 138, 25);
        TextAt(g, Caption, small, muted, 74, 39, 160, 22);
        if (mode != 2)
        {
            int x = WidthOfCard - 58;
            using (var b = new SolidBrush(mode == 1 ? tones[1] : Color.FromArgb(83, 89, 101)))
            {
                g.FillRectangle(b, D(x + 10), D(27), D(20), D(22));
                g.FillEllipse(b, D(x), D(27), D(22), D(22));
                g.FillEllipse(b, D(x + 18), D(27), D(22), D(22));
            }
            using (var b = new SolidBrush(mode == 1 ? panel : ink))
                g.FillEllipse(b, D(x + (mode == 1 ? 21 : 3)), D(30), D(16), D(16));
        }
    }
    const int WidthOfCard = 274;
    protected override void OnPaint(PaintEventArgs e)
    {
        Header(e.Graphics);
    }
    sealed class Skin : ToolStripRenderer
    {
        ErisEQ app;
        public Skin(ErisEQ a)
        {
            app = a;
        }
        protected override void OnRenderToolStripBackground(ToolStripRenderEventArgs e)
        {
            e.Graphics.Clear(app.panel);
        }
        protected override void OnRenderToolStripBorder(ToolStripRenderEventArgs e)
        {
            using (var p = new Pen(app.edge))
                e.Graphics.DrawRectangle(p, 0, 0, e.ToolStrip.Width - 1, e.ToolStrip.Height - 1);
        }
    }
    sealed class Row : ToolStripMenuItem
    {
        ErisEQ app;
        int index;
        public Row(ErisEQ a, int i, string t, EventHandler act) : base(t, null, act)
        {
            app = a;
            index = i;
            AutoSize = false;
            Padding = Padding.Empty;
            Margin = Padding.Empty;
            Size = new Size(a.D(WidthOfCard), a.D(i == 0 ? 80 : 42));
        }
        protected override void OnPaint(PaintEventArgs e)
        {
            var g = e.Graphics;
            if (Selected)
            {
                g.SmoothingMode = System.Drawing.Drawing2D.SmoothingMode.AntiAlias;
                using (var path = new System.Drawing.Drawing2D.GraphicsPath())
                {
                    int r = app.D(14), x = app.D(7), y = app.D(1), w = Width - x * 2,
                        h = Height - y * 2 - (index == 0 ? app.D(5) : 0);
                    path.AddArc(x, y, r, r, 180, 90);
                    path.AddArc(x + w - r, y, r, r, 270, 90);
                    path.AddArc(x + w - r, y + h - r, r, r, 0, 90);
                    path.AddArc(x, y + h - r, r, r, 90, 90);
                    path.CloseFigure();
                    using (var b = new SolidBrush(Color.FromArgb(46, 50, 58))) g.FillPath(b, path);
                }
            }
            if (index == 0)
            {
                app.Header(g);
                using (var p = new Pen(app.edge)) g.DrawLine(p, app.D(16), Height - 2, Width - app.D(16), Height - 2);
                return;
            }
            app.Glyph(g, index + 2, 19, 11, 20);
            app.TextAt(g, Text, app.body, app.ink, 51, 0, 195, 42);
            if (index == 2)
                app.TextAt(g, "보정 상태 유지", app.small, app.muted, 145, 0, 109, 42, true);
        }
    }
    void Display()
    {
        Rectangle area = Screen.FromPoint(Cursor.Position).WorkingArea;
        Location = new Point(area.Left + (area.Width - Width) / 2, area.Top + D(42));
        Invalidate();
        Show();
        SetWindowPos(Handle, new IntPtr(-1), Left, Top, Width, Height, 0x0010 | 0x0040);
        timer.Stop();
        timer.Start();
    }
    void RefreshEQ(bool change, bool show)
    {
        string error = null;
        try
        {
            mode = profile.Read(change);
        }
        catch (Exception ex)
        {
            mode = 2;
            show = true;
            error = ex.Message;
        }
        tray.Icon = icons[mode];
        tray.Text = "Eris EQ · " + Caption + "  |  Ctrl+Alt+E";
        menu.Invalidate();
        if (show)
            Display();
        if (error != null)
        {
            tray.BalloonTipTitle = "Eris EQ · " + Caption;
            tray.BalloonTipText = error;
            tray.BalloonTipIcon = ToolTipIcon.Warning;
            tray.ShowBalloonTip(5000);
        }
    }
    protected override void WndProc(ref Message m)
    {
        if (m.Msg == 0x312 && m.WParam.ToInt32() == 1)
        {
            RefreshEQ(true, true);
            return;
        }
        base.WndProc(ref m);
    }
    ErisEQ(bool preview)
    {
        FormBorderStyle = FormBorderStyle.None;
        StartPosition = FormStartPosition.Manual;
        ShowInTaskbar = false;
        AutoScaleMode = AutoScaleMode.None;
        DoubleBuffered = true;
        BackColor = panel;
        TopMost = true;
        using (var g = CreateGraphics()) scale = g.DpiX / 96f;
        title = new Font("Segoe UI", 12, FontStyle.Bold);
        body = new Font("Malgun Gothic", 10);
        small = new Font("Malgun Gothic", 9);
        var asm = typeof(ErisEQ).Assembly;
        for (int i = 0; i < 5; i++)
        {

            using (var stream = asm.GetManifestResourceStream(names[i] + ".png")) using (var src = new Bitmap(stream))
            {
                var img = images[i] = new Bitmap(src.Width, src.Height);
                for (int x = 0; x < src.Width; x++)
                    for (int y = 0; y < src.Height; y++)
                        img.SetPixel(x, y, Color.FromArgb(src.GetPixel(x, y).A, i < 3 ? tones[i] : muted));
                if (i < 3)
                {
                    int size = SystemInformation.SmallIconSize.Width;
                    using (var bm = new Bitmap(size, size))
                    {
                        using (var gr = Graphics.FromImage(bm))
                        {
                            gr.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
                            gr.PixelOffsetMode = System.Drawing.Drawing2D.PixelOffsetMode.HighQuality;
                            gr.DrawImage(img, new Rectangle(0, 0, size, size), new Rectangle(8, 8, 80, 80),
                                         GraphicsUnit.Pixel);
                        }
                        IntPtr h = bm.GetHicon();
                        try
                        {
                            icons[i] = (Icon)Icon.FromHandle(h).Clone();
                        }
                        finally
                        {
                            DestroyIcon(h);
                        }
                    }
                }
            }
        }
        ClientSize = new Size(D(WidthOfCard), D(76));
        RoundWindow(Handle);
        timer.Interval = 1800;
        timer.Tick += delegate
        {
            Hide();
            timer.Stop();
        };
        menu.Renderer = new Skin(this);
        menu.ShowImageMargin = false;
        menu.BackColor = panel;
        menu.AutoSize = false;
        menu.Padding = new Padding(0, D(4), 0, D(6));
        menu.Items.Add(new Row(this, 0, "EQ 전환", delegate { RefreshEQ(true, true); }));
        menu.Items.Add(new Row(this, 1, "현재 상태 확인", delegate { RefreshEQ(false, true); }));
        menu.Items.Add(new Row(this, 2, "앱 종료", delegate { Application.Exit(); }));
        menu.Size =
            new Size(D(WidthOfCard), menu.Items.Cast<ToolStripItem>().Sum(i => i.Height) + menu.Padding.Vertical);
        menu.HandleCreated += delegate
        {
            RoundWindow(menu.Handle);
        };
        if (preview)
            return;
        registered = RegisterHotKey(Handle, 1, 0x4003, 0x45);
        if (!registered)
        {
            MessageBox.Show("Ctrl+Alt+E 등록 실패. 다른 단축키 앱을 확인하세요.", "Eris EQ");
            return;
        }
        menu.Opening += delegate
        {
            RefreshEQ(false, false);
        };
        tray.ContextMenuStrip = menu;
        tray.MouseClick += delegate(object sender, MouseEventArgs e)
        {
            if (e.Button == MouseButtons.Left)
                RefreshEQ(false, true);
        };
        tray.Visible = true; // First, or a startup error has no icon to notify from.
        RefreshEQ(false, false);
    }
    void Preview()
    {
        menu.PerformLayout();
        using (var bmp = new Bitmap(Width * 2 + D(36), menu.Height + D(24))) using (var g = Graphics.FromImage(bmp))
        {
            g.Clear(Color.FromArgb(12, 13, 16));
            mode = 1;
            menu.DrawToBitmap(bmp, new Rectangle(D(10), D(10), menu.Width, menu.Height));
            for (mode = 0; mode < 2; mode++)
            {
                DrawToBitmap(bmp, new Rectangle(Width + D(24), D(10 + mode * 86), Width, Height));
                g.DrawImageUnscaled(icons[mode].ToBitmap(), Width + D(32 + mode * 30), D(176));
            }
            bmp.Save(Path.Combine(home, "preview.png"));
        }
    }

    [STAThread]
    static int Main(string[] args)
    {
        if (args.Length == 1 && args[0] == "--preview")
        {
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            using (var app = new ErisEQ(true)) app.Preview();
            return 0;
        }
        try
        {
            profile = new Profile(config);
            profile.Read(false);
        }
        catch (Exception ex)
        {
            MessageBox.Show(ex.Message, "Eris EQ · 프로필 확인 필요");
            return 2;
        }
        bool fresh;
        using (var mutex = new Mutex(true, "Local\\ErisEQHotkeyV1", out fresh))
        {
            if (!fresh)
            {
                MessageBox.Show("이미 실행 중입니다.", "Eris EQ");
                return 3;
            }
            SetProcessDPIAware();
            Application.EnableVisualStyles();
            using (var app = new ErisEQ(false))
            {
                if (!app.registered)
                    return 4;
                try
                {
                    Application.Run();
                }
                finally
                {
                    UnregisterHotKey(app.Handle, 1);
                    app.tray.Visible = false;
                    app.tray.Dispose();
                }
            }
        }
        return 0;
    }
}

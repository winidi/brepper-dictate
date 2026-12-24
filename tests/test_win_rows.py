"""Entries of lists, sliders and words in a text, in two small windows of
PowerShell that open without taking the focus. The lists in them are of the
kind many chats and mail programs have: they open an entry when it is clicked
and hear nothing when UI Automation only marks it. BREPPER_NO_WINDOWS=1
leaves them out."""
import time

import pytest

import win_controls as wc
from test_win_controls import HERE, _start, until

FORMS = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition 'public class QuietRows : System.Windows.Forms.Form { protected override bool ShowWithoutActivation { get { return true; } } }' -ReferencedAssemblies System.Windows.Forms
$f = New-Object QuietRows; $f.Text = 'Brepper Test Rows'; $f.Width = 620; $f.Height = 460
$g = New-Object Windows.Forms.DataGridView; $g.SetBounds(10, 10, 580, 130); $g.ReadOnly = $true; $g.AllowUserToAddRows = $false; $g.RowHeadersVisible = $false
[void]$g.Columns.Add('Von', 'Von'); [void]$g.Columns.Add('Betreff', 'Betreff'); [void]$g.Rows.Add('Stadtwerke', 'Rechnung'); [void]$g.Rows.Add('Autohaus', 'Rechnung')
$f.Controls.Add($g)
$t = New-Object Windows.Forms.TrackBar; $t.SetBounds(10, 150, 400, 45); $t.Minimum = 5; $t.Maximum = 30; $t.Value = 20; $t.AccessibleName = 'Bad'
$l = New-Object Windows.Forms.Label; $l.SetBounds(430, 160, 120, 24); $l.Text = '20 Grad'
$t.Add_Scroll({ $l.Text = "$($t.Value) Grad" }); $f.Controls.Add($t); $f.Controls.Add($l)
$r = New-Object Windows.Forms.RichTextBox; $r.SetBounds(10, 210, 580, 90); $r.AccessibleName = 'Text'; $r.HideSelection = $false
$r.Text = "Das Radio ist kaputt.`nDas Rad auch, und noch ein Rad."; $f.Controls.Add($r)
$b = New-Object Windows.Forms.Button; $b.SetBounds(10, 310, 90, 30); $b.Text = 'Fett'; $s = New-Object Windows.Forms.Label; $s.SetBounds(120, 316, 400, 24); $s.Text = 'nichts'
$b.Add_Click({ $s.Text = "fett: $($r.SelectedText) ab $($r.SelectionStart)" }); $f.Controls.Add($b); $f.Controls.Add($s)
$f.Add_Shown({ [Console]::Out.WriteLine($f.Handle.ToInt64()); [Console]::Out.Flush() })
$k = New-Object Windows.Forms.Timer; $k.Interval = 60000; $k.Add_Tick({ $f.Close() }); $k.Start()
[Windows.Forms.Application]::Run($f)
"""
WPF = r"""
Add-Type -AssemblyName PresentationFramework
Add-Type -TypeDefinition 'public class Kontakt { public string Name {get;set;} public string Last {get;set;} }'
[xml]$x = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Title="Brepper Test Chat" Width="560" Height="360" ShowActivated="False">
 <DockPanel><ListBox Name="lb" Width="220" DockPanel.Dock="Left"><ListBox.ItemTemplate><DataTemplate><StackPanel><TextBlock Text="{Binding Name}"/><TextBlock Text="{Binding Last}"/></StackPanel></DataTemplate></ListBox.ItemTemplate></ListBox>
  <StackPanel><TextBlock Name="head">Lea</TextBlock><ListBox Name="hears"><ListBoxItem>Hell</ListBoxItem><ListBoxItem>Dunkel</ListBoxItem></ListBox><TextBlock Name="says">-</TextBlock></StackPanel></DockPanel></Window>
"@
$w = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $x))
foreach ($n in 'Lea', 'Tobias', 'Sabine') { [void]$w.FindName('lb').Items.Add((New-Object Kontakt -Property @{Name = $n; Last = "Gruß von $n"})) }
$w.FindName('lb').Add_PreviewMouseLeftButtonUp({ $w.FindName('head').Text = $w.FindName('lb').SelectedItem.Name })
$w.FindName('hears').Add_SelectionChanged({ $w.FindName('says').Text = 'jetzt ' + $w.FindName('hears').SelectedItem.Content })
$w.Add_SourceInitialized({ [Console]::Out.WriteLine((New-Object System.Windows.Interop.WindowInteropHelper $w).Handle.ToInt64()); [Console]::Out.Flush() })
$t = New-Object Windows.Threading.DispatcherTimer; $t.Interval = [TimeSpan]::FromSeconds(60); $t.Add_Tick({ $w.Close() }); $t.Start()
[void]$w.ShowDialog()
"""


@pytest.fixture(scope="module")
def windows(tmp_path_factory):
    folder = tmp_path_factory.mktemp("rows")
    running = [_start(FORMS, folder, "rows.ps1"), _start(WPF, folder, "chat.ps1")]
    try:
        handles = []
        for p in running:
            number = next((line for line in p.stdout if line.strip().isdigit()), None)
            if number is None:
                pytest.skip("no test window could be opened")
            handles.append(int(number))
        time.sleep(0.4)
        yield handles
    finally:
        for p in running:
            p.kill()
            p.wait(5)


def one(hwnd, role, words):
    return next(c for c in wc.controls(hwnd) if c.role == role and words in c.name)


@HERE
def test_a_row_is_called_by_what_stands_in_it(windows):
    forms, chat = windows
    assert [c.name for c in wc.controls(chat) if c.role == "list item"][:3] == ["Lea · Gruß von Lea", "Tobias · Gruß von Tobias", "Sabine · Gruß von Sabine"]
    bills = [c for c in wc.controls(forms) if c.role == "row" and c.name == "Rechnung"]
    assert [c.group for c in bills] == ["Stadtwerke", "Autohaus"]


@HERE
def test_a_mark_the_program_does_not_hear_of_is_no_click(windows):
    chat = windows[1]
    assert wc.act(one(chat, "list item", "Tobias")) == "marked"         # behind other windows, so no click gets there
    assert "Lea" in wc.controls(chat).texts and "Tobias" not in wc.controls(chat).texts
    assert wc.act(one(chat, "list item", "Dunkel")) == "select"
    assert "jetzt Dunkel" in wc.controls(chat).texts


@HERE
def test_an_entry_is_clicked_where_a_click_gets_through(windows, monkeypatch):
    chat, clicked = windows[1], []
    monkeypatch.setattr(wc, "_can_click", lambda c: True)
    monkeypatch.setattr(wc, "covered_by", lambda *a: 0)
    monkeypatch.setattr(wc, "_mouse_click", lambda c, button, times, cover, at=None: clicked.append((c.name, button, times, at)))
    row = one(chat, "list item", "Sabine")
    assert wc.act(row) == "mouse"
    (name, button, times, (x, y)), (left, top, w, h) = clicked[0], row.rect
    assert (button, times) == ("left", 1) and left < x < left + w / 2 and top < y < top + h / 2     # on its first words


@HERE
def test_a_slider_stands_where_it_was_put_and_the_program_knows(windows):
    forms = windows[0]
    bad = one(forms, "slider", "Bad")
    assert bad.value == "20" and "5 to 30" in bad.state
    assert wc.act(bad, "set", "25") == "value" and until(lambda: "25 Grad" in wc.controls(forms).texts)
    wc.act(one(forms, "slider", "Bad"), "set", "0 %")
    assert until(lambda: "5 Grad" in wc.controls(forms).texts)
    with pytest.raises(wc.ControlError, match="30"):
        wc.act(one(forms, "slider", "Bad"), "set", "80")
    with pytest.raises(wc.ControlError):
        wc.act(one(forms, "slider", "Bad"), "set", "wärmer")


@HERE
def test_words_are_marked_as_whole_words_and_one_place_after_the_other(windows):
    forms = windows[0]
    text = one(forms, "field", "Text")

    def bold():
        wc.act(one(forms, "button", "Fett"))
        return next(t for t in wc.controls(forms).texts if t.startswith("fett"))
    assert wc.act(text, "mark", "rad") == "marked 1/2" and until(lambda: bold() == "fett: Rad ab 26")
    assert wc.mark(forms, "Rad") == "marked 2/2" and until(lambda: bold() == "fett: Rad ab 49")
    assert wc.mark(forms, "kaputt. Das Rad") == "marked"                 # over the end of a line
    with pytest.raises(wc.ControlError):
        wc.act(text, "mark", "Fahrrad")


def test_a_line_with_what_a_slider_can_do():
    c = wc.Control(number=2, role="slider", name="Bad", value="20", scale=(5, 30), enabled=True)
    assert c.line() == '[2] slider "Bad" (holds "20", 5 to 30)'

"""The controls of real windows through UI Automation: two small windows of
PowerShell (WPF and Windows Forms) that open without taking the focus and
close with the tests. Nothing needs the mouse or the keys, so the tests also
run while somebody works at the PC. BREPPER_NO_WINDOWS=1 leaves them out."""
import os
import subprocess
import sys
import time

import pytest

import win_controls as wc

HERE = pytest.mark.skipif(sys.platform != "win32" or bool(os.environ.get("BREPPER_NO_WINDOWS")), reason="needs Windows and a desktop")

FORMS = r"""
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition 'public class QuietForm : System.Windows.Forms.Form { protected override bool ShowWithoutActivation { get { return true; } } }' -ReferencedAssemblies System.Windows.Forms
$f = New-Object QuietForm; $f.Text = 'Brepper Test Forms'; $f.Width = 420; $f.Height = 330
function add($c, $top, $left, $name) { $c.Top = $top; $c.Left = $left; $c.Width = 160; if ($name) { $c.AccessibleName = $name }; $f.Controls.Add($c); $c }
$l = New-Object Windows.Forms.Label; $l.Text = 'Betrag:'; [void](add $l 10 10)
$t = add (New-Object Windows.Forms.TextBox) 10 180
$p = New-Object Windows.Forms.TextBox; $p.UseSystemPasswordChar = $true; $p.Text = 'geheim123'; [void](add $p 40 180 'Passwort')
$n = New-Object Windows.Forms.TextBox; $n.Text = '4711'; [void](add $n 70 180 'PIN')
$c = New-Object Windows.Forms.CheckBox; $c.Text = 'Dunkler Modus'; [void](add $c 70 10)
$b = New-Object Windows.Forms.Button; $b.Text = 'Speichern'; [void](add $b 100 10)
$d = New-Object Windows.Forms.Button; $d.Text = 'Leeren'; [void](add $d 100 180)
$s = New-Object Windows.Forms.Label; $s.Text = 'bereit'; [void](add $s 140 10)
$m = New-Object Windows.Forms.TextBox; $m.Multiline = $true; $m.Height = 90; $m.Text = "Liebe Oma,`r`nbis bald"; [void](add $m 170 10 'Brief')
$b.Add_Click({ $s.Text = 'gespeichert ' + $t.Text })
$d.Add_Click({ $r = [Windows.Forms.MessageBox]::Show($f, 'Wirklich alles entfernen?', 'Frage', 'YesNo'); $s.Text = "Antwort $r" })
$f.Add_Shown({ [Console]::Out.WriteLine($f.Handle.ToInt64()); [Console]::Out.Flush() })
$k = New-Object Windows.Forms.Timer; $k.Interval = 60000; $k.Add_Tick({ $f.Close() }); $k.Start()
[Windows.Forms.Application]::Run($f)
"""
WPF = r"""
Add-Type -AssemblyName PresentationFramework
[xml]$x = @"
<Window xmlns="http://schemas.microsoft.com/winfx/2006/xaml/presentation" Title="Brepper Test WPF" Width="460" Height="380" ShowActivated="False">
 <DockPanel><Menu DockPanel.Dock="Top"><MenuItem Header="_Datei"><MenuItem Header="_Neu"/></MenuItem></Menu>
  <TabControl><TabItem Header="Allgemein"><StackPanel>
    <TextBox Name="nm" AutomationProperties.Name="Name"/><RadioButton GroupName="g">Rot</RadioButton><RadioButton GroupName="g">Blau</RadioButton>
    <ComboBox AutomationProperties.Name="Land"><ComboBoxItem>Deutschland</ComboBoxItem><ComboBoxItem>Polen</ComboBoxItem></ComboBox>
    <Slider AutomationProperties.Name="Rabatt" Minimum="0" Maximum="50" Value="10"/><Button IsEnabled="False">Gesperrt</Button></StackPanel></TabItem>
   <TabItem Header="Liste"><StackPanel><ListBox Name="lb" Height="150"/>
     <GroupBox Header="Rechnung Mai"><Button>Entfernen</Button></GroupBox><GroupBox Header="Rechnung Juni"><Button>Entfernen</Button></GroupBox></StackPanel></TabItem>
  </TabControl></DockPanel></Window>
"@
$w = [Windows.Markup.XamlReader]::Load((New-Object System.Xml.XmlNodeReader $x))
1..200 | ForEach-Object { [void]$w.FindName('lb').Items.Add("Eintrag $_") }
$w.Add_SourceInitialized({ [Console]::Out.WriteLine((New-Object System.Windows.Interop.WindowInteropHelper $w).Handle.ToInt64()); [Console]::Out.Flush() })
$t = New-Object Windows.Threading.DispatcherTimer; $t.Interval = [TimeSpan]::FromSeconds(60); $t.Add_Tick({ $w.Close() }); $t.Start()
[void]$w.ShowDialog()
"""


def _start(script, folder, name):
    path = folder / name
    path.write_text(script, encoding="utf-8-sig")
    return subprocess.Popen(["powershell", "-NoProfile", "-STA", "-ExecutionPolicy", "Bypass", "-File", str(path)],
                            stdout=subprocess.PIPE, text=True, errors="replace", creationflags=0x08000000)


@pytest.fixture(scope="module")
def windows(tmp_path_factory):
    folder = tmp_path_factory.mktemp("windows")
    running = [_start(FORMS, folder, "forms.ps1"), _start(WPF, folder, "wpf.ps1")]
    try:
        handles = []
        for p in running:
            # PowerShell may have a warning to say first; at the end of the output there is no window
            number = next((line for line in p.stdout if line.strip().isdigit()), None)
            if number is None:
                pytest.skip("no test window could be opened")
            handles.append(int(number))
        time.sleep(0.4)
        yield handles
    finally:
        for p in running:
            p.kill()


@pytest.fixture
def forms(windows):
    return windows[0]


@pytest.fixture
def wpf(windows):
    return windows[1]


def by(found, role, name, group=""):
    return next(c for c in found if c.role == role and c.name == name and group in c.group)


def until(fn, seconds=2.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if fn():
            return True
        time.sleep(0.05)
    return False


@HERE
def test_reading_is_quick_and_complete(forms):
    found = wc.controls(forms)
    assert {("field", "Betrag:"), ("field", "Passwort"), ("checkbox", "Dunkler Modus"), ("button", "Speichern")} <= {(c.role, c.name) for c in found}
    assert [c.number for c in found] == list(range(1, len(found) + 1)) and "bereit" in found.texts and not found.dialog
    assert wc.controls(forms).ms < 1500 and found.signature() == wc.controls(forms).signature()


@HERE
def test_a_password_is_never_told_nor_typed(forms):
    found = wc.controls(forms)
    field = by(found, "field", "Passwort")
    assert field.password and not field.value and "password" in field.state
    assert "geheim123" not in wc.text_of(forms) + repr([c.line() for c in found])
    with pytest.raises(wc.ControlError):
        wc.act(field, "set", "x")


@HERE
def test_a_field_for_a_pin_that_does_not_say_what_it_is(forms):
    field = by(wc.controls(forms), "field", "PIN")
    assert field.password and not field.value and "4711" not in field.line()
    assert "4711" not in wc.text_of(forms)
    with pytest.raises(wc.ControlError):
        wc.act(field, "set", "1")


@HERE
def test_nothing_is_pressed_once_nobody_waits_for_it(forms):
    found = wc.controls(forms)
    for name, role, does in (("Betrag:", "field", "set"), ("Dunkler Modus", "checkbox", "click")):
        with pytest.raises(wc.ControlError):
            wc.act(by(found, role, name), does, "1,00", still=lambda: False)
    now = wc.controls(forms)
    assert by(now, "field", "Betrag:").value != "1,00" and by(now, "checkbox", "Dunkler Modus").checked == by(found, "checkbox", "Dunkler Modus").checked
    with pytest.raises(wc.ControlError):                # a program that woke up after the deadline
        wc._in_time(type("Worker", (), {"stuck": True}), None)


@HERE
def test_what_cannot_be_read_is_not_written_over(forms, monkeypatch):
    monkeypatch.setattr(wc, "_full_value", lambda el: None)
    field = by(wc.controls(forms), "field", "Brief")
    assert wc.act(field, "append", "neu") == "type" and by(wc.controls(forms), "field", "Brief").value.startswith("Liebe Oma")


@HERE
def test_writing_and_pressing(forms):
    found = wc.controls(forms)
    assert wc.act(by(found, "field", "Betrag:"), "set", "12,50 €") == "value"
    wc.act(by(found, "button", "Speichern"))
    assert until(lambda: "gespeichert 12,50 €" in wc.controls(forms).texts)


@HERE
def test_adding_to_a_document_keeps_what_is_there(forms):
    found = wc.controls(forms)
    assert found.document.startswith("Liebe Oma")
    wc.act(by(found, "field", "Brief"), "append", "\nDein Enkel")
    assert by(wc.controls(forms), "field", "Brief").value.split() == ["Liebe", "Oma,", "bis", "bald", "Dein", "Enkel"]


@HERE
def test_check_only_changes_what_is_not_so_yet(forms):
    box = by(wc.controls(forms), "checkbox", "Dunkler Modus")
    wc.act(box, "check")
    assert until(lambda: by(wc.controls(forms), "checkbox", "Dunkler Modus").checked)
    assert wc.act(by(wc.controls(forms), "checkbox", "Dunkler Modus"), "check") == "already"


@HERE
def test_a_dialog_box_that_a_button_opens(forms):
    import ctypes
    wc.act(by(wc.controls(forms), "button", "Leeren"))
    top = ctypes.windll.user32.GetLastActivePopup
    top.restype, top.argtypes = ctypes.c_void_p, [ctypes.c_void_p]
    assert until(lambda: top(forms) != forms, 4)
    asked = wc.controls(top(forms))
    assert asked.dialog and any("Wirklich alles entfernen?" in t for t in asked.texts)
    no = [c for c in asked if c.role == "button"][-1]
    wc.act(no)
    assert until(lambda: "Antwort No" in wc.controls(forms).texts)


@HERE
def test_choosing_sliding_and_what_is_switched_off(wpf):
    found = wc.controls(wpf)
    assert "Polen" in wc.choose(by(found, "dropdown", "Land"), "polen")
    with pytest.raises(wc.ControlError, match="Deutschland"):
        wc.choose(by(found, "dropdown", "Land"), "Spanien")
    wc.act(by(found, "slider", "Rabatt"), "set", "50%")
    wc.act(by(found, "radio", "Blau"))
    found = wc.controls(wpf)
    assert by(found, "slider", "Rabatt").value == "25" and by(found, "radio", "Blau").checked and not by(found, "radio", "Rot").checked
    with pytest.raises(wc.ControlError):
        wc.act(by(found, "button", "Gesperrt"))


@HERE
def test_an_entry_that_is_not_to_be_taken(wpf):
    def no(entry):
        raise RuntimeError(entry)
    before = by(wc.controls(wpf), "dropdown", "Land").value
    with pytest.raises(RuntimeError, match="Deutschland"):      # "deutsch" fits it, and that is what is asked about
        wc.choose(by(wc.controls(wpf), "dropdown", "Land"), "deutsch", check=no)
    assert by(wc.controls(wpf), "dropdown", "Land").value == before


@HERE
def test_a_row_with_another_number_is_another_row(wpf):
    wc.act(by(wc.controls(wpf), "tab", "Liste"))
    assert until(lambda: any(c.role == "list item" for c in wc.controls(wpf)))
    row = next(c for c in wc.controls(wpf) if c.role == "list item")
    row.name = "Eintrag 999"                            # what it was called when the list had not scrolled yet
    with pytest.raises(wc.Changed):
        wc.act(row)
    wc.act(by(wc.controls(wpf), "tab", "Allgemein"))


@HERE
def test_tabs_long_lists_and_twins(wpf):
    old = by(wc.controls(wpf), "field", "Name")
    wc.act(by(wc.controls(wpf), "tab", "Liste"))
    assert until(lambda: any(c.role == "list item" for c in wc.controls(wpf)))
    found = wc.controls(wpf)
    assert {c.group for c in found if c.name == "Entfernen"} == {"Rechnung Mai", "Rechnung Juni"}
    assert found.scrolls == 0 and wc.scroll(wpf, "bottom") and until(lambda: any(c.name == "Eintrag 200" for c in wc.controls(wpf)))
    with pytest.raises(wc.ControlError):                # the field of the other tab is gone
        wc.act(old, "set", "x")
    wc.act(by(wc.controls(wpf), "tab", "Allgemein"))


@HERE
def test_a_picture_within_its_limits(wpf):
    pic = wc.picture(wpf, max_side=300, max_bytes=20_000)
    assert pic[:2] == b"\xff\xd8" and len(pic) <= 20_000


@HERE
def test_a_window_that_is_gone():
    with pytest.raises(wc.ControlError):
        wc.controls(0x7FFFFFF0)


def test_a_line_for_the_model():
    c = wc.Control(number=3, role="checkbox", name="Dunkler Modus", group="Anzeige", checked=True, enabled=True)
    assert c.line() == '[3] checkbox "Dunkler Modus" in "Anzeige" (checked)'
    assert not wc.Control(number=1, role="button", name="x", enabled=False).state == []


@pytest.mark.parametrize("raw, name", [("\ue74e Speichern", "Speichern"), ("Zeile\r\nzwei", "Zeile zwei"), ("Jetzt kau\u200bfen", "Jetzt kaufen"), (None, "")])
def test_names_are_cleaned(raw, name):
    assert wc.clean(raw) == name


@HERE
def test_a_change_in_a_window_is_heard_and_the_silence_after_it(forms):
    stir = wc.Stir().follow(forms)
    try:
        field = next(c for c in wc.controls(forms) if c.role == "field" and not c.password)
        before = stir.heard
        wc.act(field, "set", "gehört")
        assert until(lambda: stir.heard > before) and stir.quiet_for() < 1
        assert until(lambda: stir.quiet_for() > 0.1)
        assert stir.follow(forms) is stir and stir.quiet_for() > 0.1          # the same program: nothing begins anew
        wc.act(field, "set", "")
    finally:
        stir.stop()
    assert stir._thread is None


def test_the_columns_beside_a_file_are_told():
    c = wc.Control(role="list item", name="Rechnung 12", number=4, selected=True)
    c.columns = ("14.12.2026 10:22", "PDF-Dokument", "12 KB")
    assert c.line() == '[4] list item "Rechnung 12" (selected, 14.12.2026 10:22, PDF-Dokument, 12 KB)'


# ---------------------------------------------------------------- LibreOffice, which hears only the mouse and the keys (measured with the real one)
def is_office(monkeypatch, cls="SALSUBFRAME"):
    monkeypatch.setattr(wc, "_window", lambda hwnd: (1, cls, "Sortierung"))


def dropdown(opened, shows=("Kunde", "Ort", "Umsatz")):
    """What controls() finds: the closed list, and with its entries once it was clicked."""
    at = [wc.Control(role="list item", name=n, rect=(100, 224 + 17 * i, 172, 17), hwnd=5, _ref=object()) for i, n in enumerate(shows)]
    tabs = [wc.Control(role="list item", name=n, rect=(10, 173 + 70 * i, 80, 70), hwnd=5, _ref=object()) for i, n in enumerate(["Umsatz und mehr", "Optionen"])]
    return tabs + (at if opened else [])


def by_hand(monkeypatch, shows=("Kunde", "Ort", "Umsatz")):
    is_office(monkeypatch)
    did = []
    monkeypatch.setattr(wc, "act", lambda c, action="click", **kw: did.append(c.name) or "mouse")
    monkeypatch.setattr(wc, "controls", lambda hwnd, painted=True: dropdown("Spalte" in did, shows))
    return did, wc.Control(role="dropdown", name="Spalte", rect=(100, 200, 172, 23), hwnd=5, _ref=object())


def test_an_entry_is_clicked_in_the_list_that_opened(monkeypatch):
    did, column = by_hand(monkeypatch)
    assert wc.choose(column, "umsatz") == "Umsatz" and did == ["Spalte", "Umsatz"]          # the tab at the side with that word is none of its entries


def test_an_entry_that_is_not_there_is_told_with_those_that_are(monkeypatch):
    did, column = by_hand(monkeypatch)
    with pytest.raises(wc.ControlError, match="Kunde, Ort, Umsatz"):
        wc.choose(column, "Datum")
    assert did == ["Spalte", "Spalte"]                                                      # the list is closed again


def test_an_entry_that_was_not_agreed_to_is_not_clicked(monkeypatch):
    did, column = by_hand(monkeypatch)

    def no(entry):
        raise RuntimeError(entry)
    with pytest.raises(RuntimeError, match="Umsatz"):
        wc.choose(column, "umsatz", check=no)
    assert did == ["Spalte", "Spalte"]


@pytest.mark.parametrize("cls, title, letter", [("SALFRAME", "Angebot.docx – LibreOffice Writer", True), ("SALFRAME", "Umsatz.xlsx – LibreOffice Calc", False),
                                                ("SALSUBFRAME", "Suchen und Ersetzen", False), ("OpusApp", "Angebot - Word", False)])
def test_where_the_search_of_the_program_marks_the_words(monkeypatch, cls, title, letter):
    from types import SimpleNamespace as NS
    is_office(monkeypatch, cls)
    assert wc.finds_to_mark(NS(hwnd=5, exe="soffice", title=title)) is letter
    assert wc.wants_hands(5) is cls.startswith("SAL")


def test_the_paragraphs_of_a_letter_are_read(monkeypatch):
    monkeypatch.setattr(wc, "_pattern", lambda el, which: wc._Ref(el) if el else None)
    monkeypatch.setattr(wc, "_bstr", lambda el, *a: {1: "Angebot Terrasse", 2: "Der Preis beträgt 3.900 Euro."}[el])
    monkeypatch.setattr(wc._Ref, "__del__", lambda self: None, raising=False)

    def tree():
        out = []
        for kind, name, parent, el in ((wc.WINDOW, "Angebot", -1, 0), (wc.DOCUMENT, "Angebot", 0, 0), (wc.CUSTOM, "", 1, 1), (wc.CUSTOM, "", 1, 2), (wc.CUSTOM, "", 0, 1)):
            n = wc._Node(wc._Ref(el), parent)
            n.type, n.name = kind, name
            out.append(n)
        return out
    nodes = tree()
    wc._paragraphs(nodes, "SALFRAME")
    assert [(n.type, n.name) for n in nodes[2:]] == [(wc.TEXT, "Angebot Terrasse"), (wc.TEXT, "Der Preis beträgt 3.900 Euro."), (wc.CUSTOM, "")]
    nodes = tree()
    wc._paragraphs(nodes, "Notepad")
    assert [n.name for n in nodes[2:]] == ["", "", ""]

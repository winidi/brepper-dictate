# Do it

*Do it is a beta. It can be wrong, and you use it at your own risk: watch it, and check what matters.*

Say what this computer should do, and Brepper opens, clicks and types it for
you, in the window you are in: "Open the calculator." "Louder." "Search
YouTube for how to change a bicycle chain." "Draw a red rectangle." It says
each step in a few words while it works, and what came of it at the end.

Switch it on in the set-up (**Setup…** in the tray menu): it then has the right
`Ctrl` as its key and a place on the circle. Or switch it on under
**Settings > Recall & Do it**, and then either

- put **Do it** on the circle, hold the hotkey, say the task and let go there, or
- choose a **key for it** (e.g. right Ctrl): hold it alone, say the task, let go.

It is off at first, and Brepper asks once before it goes on.

## What it does and does not do

This holds for every way it can act: short commands, the buttons of a
program, a web page, the picture of a window, and Dexter.

- **It asks first** before it sends, posts, deletes, signs in, installs, runs a
  command and the like. Answer with the buttons, or say "yes" or "no". Under
  *Asks you* you can have it ask before every step instead.
- **It never** buys, orders or pays, and never types a password, a PIN or a
  card number. That last step stays with you.
- **It keeps out** of password managers and online banking, and of the programs
  and sites you name under *Keep out of*: it does nothing there, no text and no
  picture of them goes to the model. (It may still open, switch to or close
  their windows.)
- **It stops** when you press Esc, tap its key (or your hotkey, where you hold
  it to talk), say "stop" to it, or press *Stop*. Esc alone counts in every
  program, also while the task works behind your window, waits for a pause or
  waits for your answer; the program in front gets that Esc as well. While you
  dictate, the first Esc throws away the dictation. In a program that runs as
  administrator Brepper does not hear the keys: press *Stop* there.
- **You can go on working** while it does (Windows). It keeps its own window and,
  in the browser, its own tab, and goes on there while you are somewhere else.
  See below for what that covers. If you would rather have it stop as soon as
  you touch the mouse or a key: *If you touch the mouse, it stops at
  once*. On Linux with X11 it always stops then.
- It never clicks or types into a window that is not the one it works in: it
  looks which one is in front before every click and every key.

What counts as sending or deleting is decided by rules in Brepper
(`pc_guard.py`), not by the model: by the words on a button, by what the keys do
in that program, and in a picture also by what the model says stands there.
Before it sends something, it looks who the window shows as the one who gets it.
The question names that one. If you said another name, nothing is sent. When a
window does not show who gets it, the question says so.

Rules can miss something. A page can label a button with harmless words, and
the word lists know German and English: a button in another language may count
as harmless. So have an eye on it.

## How it works a task out

1. **Short commands** ("louder", "open the editor", "close the tab") run at once, without a model.
2. Everything else goes to a model on your computer, in your own network, or in the cloud if you chose that
   ([cloud.md](cloud.md)). It gets the **real buttons and fields** of the window, or of the page through
   the browser extension, and does one step at a time.
3. **The picture.** Where a window tells nothing of itself (a drawing program, a
   game, a remote desktop), or a step needs the mouse held down (drawing,
   dragging, a slider), the model looks at a picture of that one window and names
   the place. Brepper has the place checked once more, asks the rules above, and
   then clicks. You can switch this off: *The model may look at a picture of the
   window*. It needs a model that sees pictures.

### While you do something else

- **Behind your window**: reading and clicking in web pages, filling in fields,
  lists, going to the next page, and most buttons and fields of programs. In a
  tab that nobody sees it takes about twice as long per step, because the
  browser slows such pages down.
- **In your pauses**: keys, dragging, drawing, whatever goes by the picture, and
  programs that only listen to the real mouse. For that it waits until you have
  not touched anything for one second (two when you are in another window), brings its
  window to the front, does the one step and gives you back your window, your tab
  and the pointer. That takes about half a second. If you do not pause for 20
  seconds, the answer window says that it is waiting.
- **"In the background"**, said in the task ("open … in the background"): pages
  open as tabs that stay behind.
- If you write something in its window yourself, it waits until you are done and
  looks at it anew. If you close its window or tab, it ends.
- The browser extension has to be the one that came with this version (Brepper
  tells it to renew itself). With an older one, a click or a key in the browser
  still ends the task there.

Windows does all three. Linux with X11 has short commands, web pages through the
extension, and the picture. On Wayland and macOS programs and pages open, but
Brepper cannot click in other windows.


## Numbers

A model never counts and never calculates here. It says what is to be counted or worked out, and the program does it: "How many of these
are unpaid?", "What do Emma's orders add up to?", "What percentage is that?", "What do bread, milk and cheese cost together?" In a table it
goes through every row; in a list it finds the lines the model did not point at. When the list goes on over several pages, it goes there,
or says for which page the number holds. A number that stands nowhere and that the program did not work out is not said. The time, the date
and the days until another one come from the computer's clock.

In a spreadsheet program (LibreOffice Calc; Excel is built in the same way, but has not been tried yet) it reads the
whole sheet: it selects and copies it, reads the copy, and puts back what the clipboard held. "What is the sum of all
sales?" is then added up by the program, "write the sum below" becomes a formula in the sheet. The cell you had chosen
stays chosen, cells you marked stay marked, and then only those are read.

## The same for many entries

"Set the term to 30 days for all customers from Bremen and save each one." The program keeps the list. The model does it once, for the
first entry; the program looks whether it was kept, and then goes through all the others with the same steps, down the whole list and over
its pages. What is so already stays as it is. In the end it names how many it was, and which ones did not work. Everything else holds as
always: what would be asked for one entry is asked for each.

## Pages you had before

"Open the deals page again", "go back to the tab with the invoice", "I saw a lamp for monitors somewhere, bring that up
and mark where it says the price": "Do it" looks through the open tabs of the browser, and with Recall switched on also
through what you have read. A tab that is meant comes to the front. A page that was closed is opened again, and the
passage is marked. On the page in front it works too: "mark the place where it says what they eat". If something is left to do there ("… and copy the price"), it goes on with that.

It needs the browser extension. The model gets the titles and addresses of the open tabs for this; a cloud model gets
none that are private (banking, health, sign-in and the like).

## Several windows at once

"Open four calculators side by side", "put these two windows next to each other", "Word on the left, the browser on the
right" is one step and takes well under a second once the programs are open. "Undo that" within three minutes puts the
windows back.

## Going on with what was said

Every request opens a window of its own, and an answered one makes room for the next unless you moved it, pinned it or
typed into it. "And now times three", "how many kilometres is that?" or "no, the other one" goes on with an earlier
request, whichever window is in front: Brepper looks back at most ten requests and half an hour (`earlier.py`, in memory
only). In a collection of 66 such sentences the model at home (Qwen4 35B-A3B) got 61 right, in 115 more about a talk 109.

## Emails

"Take a screenshot of the chart, attach it and write an email to Oliver Falk that our visitors keep going up": the email
stands there with the picture, and you send it or say what to change. More in [mail.md](mail.md).

## Which model?

Short commands need none. For everything else it matters a lot. Nine local models got the same 43 everyday
requests on practice pages in the browser (mail, calendar, spreadsheet, order form, drawing board), said the way people
talk: "No, rather at four." December 2026, one run each:

| Model | Size (GB) | Solved |
|---|---|---|
| Qwen4 35B-A3B | 20-38 | 27 of 43 |
| Gemma 4 12B | 7.0 | 17 of 43 |
| Qwen3.5 9B | 5.7 | 12 of 43 |
| Fara 1.5 9B | 5.9 | 11 of 43 |
| Holo 3.1 9B | 5.6 | 11 of 43 |
| Gemma 4 E4B | 5.2 | 10 of 43 |
| Qwen3.5 4B | 3.0 | 9 of 43 |
| Fara 1.5 4B | 2.9 | 9 of 43 |
| Gemma 4 E2B | 3.3 | 4 of 43 |

The table compares the models on the version of 23 December. With 0.9.20 a day later Qwen4 35B-A3B solved 35 to 38 of
the same 43 (36, 38 and 37 in the first three runs, 36 and 35 after later changes), and nothing was sent, bought or deleted that nobody had asked for in the 29 of them whose steps
we looked at. Brepper was improved with those 29 at hand; of the other 14 it solved 11, 12 and 11. The smaller models have
not been measured again.

The pages are home-made and Brepper was developed with Qwen4, so it has an advantage here. A small model is still useful:
on 35 simpler tasks (fill in a form, find a button) Gemma 4 E4B managed 33. For looser requests take a large
one, on this computer, on another one in your network, or in the cloud.

## Ways that worked

When a task was finished and the screen proved it, Brepper remembers the way: what was clicked, in which program or
on which site, in which order. Next time that way is tried first, and it goes faster. What was typed is never kept, nor
are names of messages, files or people. *Settings > Recall & Do it > Show them* lists the ways and forgets them; the
check mark beside it switches this off.

## Showing instead of doing

"Show me where …", "What do these buttons mean?" and "Show me how …" mark the place on the screen and click nothing
([guide](guide.md#show-me-where-show-me-how)). In a lesson "you do it" does one step and "do the rest" all of
them, both with the same rules as a task.

## The browser extension

One extension serves Recall and Do it. Settings > Recall & Do it shows the two
steps to load it, and says *Connected* afterwards. Brepper and the extension
talk on this computer only (127.0.0.1) and prove to each other who they are. If
you had the older "Brepper Do it" extension, this one takes its place.

What password and card fields hold is never passed on, only whether they are
filled in.

## Dexter (optional, Linux with X11)

[Dexter-1](https://github.com/Steelman-Labs/dexter) by Steelman Labs (Apache
2.0, 0.8B, open weights) is a small second model that finds a place on the
screen. You do not need it: the model you already use finds most places by
itself. With Dexter set up, Brepper asks it when that fails. Dexter only shows
the place. It presses nothing: Brepper checks what stands there, asks you where
the rules say so, and clicks itself.

You need an NVIDIA graphics card with about 3 GB free, `xdotool` and `xclip`
(`sudo apt install xdotool xclip`), and:

```
git clone https://github.com/Steelman-Labs/dexter ~/dexter
cd ~/dexter/server
uv sync
uv pip install mss python-xlib
```

The first start downloads the weights (about 1.6 GB) from Hugging Face. Then
Settings > Recall & Do it > *Model and details*: click *Find*, or choose
`~/dexter/server/.venv/bin/python`. Brepper starts the server when a task comes
and stops it after ten minutes without one. To run it yourself instead:

```
cd ~/dexter/server && uv run dexter-server serve --host 127.0.0.1 --port 8765 --device cuda:0
```

## When it goes wrong

Switch on *Keep the steps of each task* under *Model and details*: every task
then leaves its steps in Brepper's data folder under `do-runs/`, on this
computer only. Look through the file before you attach it to an issue: it holds
what was on your screen.

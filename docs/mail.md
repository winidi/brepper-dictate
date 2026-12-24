# Emails in one sentence

Part of [Do it](do-it.md). Say what the email is about, and it stands there, ready to send:

- "Take a screenshot of the chart, attach it and write an email to Oliver Falk that our visitors keep going up."
- "Mail an Anna, dass ich morgen eine halbe Stunde später komme."
- "Send Oliver the invoice November by email, he should pay it by Friday."
- "Answer her that Friday works." (with her email in front)

Your model writes the text from what you said, and from the page in front when your words point at it ("summarise this for
Anna"). The picture is taken from the window in front. No mail connection is needed for that.

## Changing it

Say it or type it below the email: "shorter", "more formal", "add that I am in the office on Monday", "without the
picture", "to Anna instead of Oliver", "in English", "undo that". You can also click into the text and type.

## Whose address?

It comes from the page in front, from your wishes ("Oliver Falk is oliver@example.com") or from your agent's contacts.
It is never made up. With two people called Anna, or none, the email asks which address you mean.

## Sending it

Brepper has no mailbox of its own. You see the ways you have:

| Way | Who sends | The attachment |
|---|---|---|
| Hermes | Hermes, from your mailbox | as a file path on this computer |
| Claude | Claude Code with your mail connection | only when its mail tool takes a file |
| Gmail, Outlook, Yahoo in the browser | you | on the clipboard, Ctrl+V puts it in |
| Thunderbird, classic Outlook | you | attached (built from their documentation, not yet tried with the real programs) |
| another mail program | you | on the clipboard |

Before an agent sends anything, Brepper shows the address, the subject and the attachment and asks. Without your yes
nothing leaves. Claude may use the mail tool for exactly this email and nothing else: another address, another text or
another file is refused.

## What is checked

Code compares the text with what you said and with the page: figures, days, times, addresses and links nobody said are
written again or marked. The model still adds a friendly sentence now and then, so read the email before you send it.

With a [cloud model](cloud.md) the same rules hold as for everything else: a private window is not read for the email, and
no part of it is looked for.

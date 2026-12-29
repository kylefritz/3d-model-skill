# Shared parts of a handoff guide

The sections every "build on this model" guide has in common ([docs/handoff.md](../../docs/handoff.md)),
one file each. Write `{{comments}}` in `handoff/AGENTS.md` and `agent_kit.py`, beside this folder, puts
`comments.md` there. The guide keeps its own headings, and adds the site's own points under a part.

| In the guide | What it says | Words it needs |
| --- | --- | --- |
| `{{signin}}` | Getting the data behind a sign-in: an agent signs in as the person it works for, or takes the kit from them. Never a password, a code or a key. | `signin_steps`, `kit_place` |
| `{{no_login}}` | Getting the data where there is no sign-in: fetch it. | |
| `{{comments}}` | Reading and leaving notes: the addresses, the fields, and to ask first. | `keeper`, `comment_page`, `pin_frame` |
| `{{conventions}}` | Data first, a source for every value, real forms, colours, trees, what stays private. | |
| `{{building}}` | Work in a layer of your own, and check it against the data. | |
| `{{proposing}}` | How a correction, a bigger change and a proposal reach whoever keeps the model. | `keeper` |

The words are the site's own, in its `handoff.json`:

```json
"words": {
  "keeper": "the owner",
  "signin_steps": "https://example.com/how-an-agent-signs-in",
  "kit_place": "the viewer's panel",
  "comment_page": "model",
  "pin_frame": "the site frame, in metres"
}
```

`signin_steps` is the page that tells a person's agent how to sign in, `comment_page` the page name the
site's comments are kept under, `kit_place` where in the viewer the "Build on this model" line is.

Write the frame, the files, the ids and what is measured by hand: they are why the guide exists, and a
shared sentence about them would be wrong somewhere. A placeholder nothing fills in stops the build.
Copy the folder whole, with `agent_kit.py`; to say something differently on one site, write that section
by hand there.

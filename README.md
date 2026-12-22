# Essay editor

A playbook an AI assistant follows to review and edit an essay. It fixes the argument and the facts first, then removes the machine-sounding prose, and it keeps the essay sounding like the person who wrote it.

It works on op-eds, articles, reports, policy papers and other long nonfiction, in Word, Markdown or plain text.

## Install

**Claude app (claude.ai or desktop):** download `essay-editor.zip` from the [latest release](https://github.com/MahmoudHalat/essay-editor/releases/latest). In Settings, open the skills section and upload the zip as it is, without unzipping it. Code execution has to be on for the script to run.

**Claude Code:** clone it into your skills folder, so you have `~/.claude/skills/essay-editor/SKILL.md`:

```
git clone https://github.com/MahmoudHalat/essay-editor.git ~/.claude/skills/essay-editor
```

Run `git pull` in that folder to update it later.

**Any other assistant:** give it the folder and say "follow SKILL.md". If it cannot run several agents, open a new chat for each reviewer in `references/reviewers.md`.

## Use

Share your draft and say one of these:

- "Review this essay." You get a report and nothing is changed.
- "Edit this essay and keep it sounding like me." The full job.
- "Just take out the AI-sounding bits." Wording only.
- "Which of these two versions is better?"

**Three things make the result much better:**

1. **Two or three pieces you wrote yourself, without AI,** 1,500 words or more in total.
2. **Your sources or data,** so facts can be checked.
3. **One sentence saying what you want readers to remember.**

You get back the edited essay, a page on what changed and why, and a list of things only you can decide. Your original is never touched.

## What is inside

| File | What it does |
|---|---|
| `SKILL.md` | The eight steps, with a check after each |
| `references/slop.md` | How to spot and fix machine-sounding prose, and what to leave alone |
| `references/voice.md` | How to capture a voice, keep it and strengthen it |
| `references/reviewers.md` | Prompts for the independent readers, and how to check claims |
| `scripts/essay.py` | Finds suspect phrases, measures a voice, and lists what an edit changed |
| `evals/` | Test cases and results |

The script runs on your computer, sends nothing anywhere, and needs only Python 3:

```
python3 scripts/essay.py scan essay.docx
python3 scripts/essay.py voice old-piece-1.docx old-piece-2.md -o voice.json
python3 scripts/essay.py compare before.docx after.docx --voice voice.json
```

## Limits

- It is not an AI detector. A flag shows where to look, not who wrote something.
- The script reads English only, and it misses polished AI prose. The reading passes in `references/slop.md` catch more.
- A long essay with the full set of reviewers uses a lot of tokens. Short pieces use fewer reviewers.
- It cannot supply your experience. When the essay needs that, it asks you.
- If a school, client or publisher has rules on AI help, follow them.

## Credits

MIT licence. The general phrase scanner in `scripts/vendor/` is [slop-cop](https://github.com/MahmoudHalat/slop-cop), also MIT. The playbook's text is original. It was informed by reading these projects: [Humanizer](https://github.com/blader/humanizer) and Wikipedia's [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing), [compound-writing](https://github.com/EveryInc/compound-writing), [avoid-ai-writing](https://github.com/conorbronsdon/avoid-ai-writing), [no-ai-slop](https://github.com/petergyang/no-ai-slop), [first-reader](https://github.com/Shubhamsaboo/awesome-llm-apps), [deliberation](https://github.com/antonbabenko/deliberation), [academic-humanizer](https://github.com/AIScientists-Dev/academic-humanizer) and [sepia](https://github.com/Nanako0129/sepia).

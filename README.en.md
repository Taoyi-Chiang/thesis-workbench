<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/PAWE-white.svg">
    <img src="docs/images/PAWE.svg" alt="PAWE" width="420">
  </picture>
</p>

# Pack for Academic Writing with Ecstasy (PAWE)

[中文](README.md)｜English

This is a small tool that helps you manage your academic writing. It is made for people working on a dissertation, journal articles or conference papers, often several at once.

When you write over a long time, your material gets scattered: quotations in one file, an outline in another, and you have to search your inbox to find out where you sent a paper and how long it has been under review. This tool keeps all of that in one folder on your computer and lets an AI assistant, such as Claude, organise and update it for you.

**It manages your writing. It does not find sources.** It cannot search historical texts or journals, read scanned pages, or check page numbers for you. Quotations and references have to come from you, or from search tools that you connect yourself.

> **Please note:** if you ask an AI to find quotations without giving it any sources, it may invent sentences, titles or page numbers. Check every one against the original before you use it in your work.

## What you need

**Required**

1. **A computer** running Windows or macOS. The tool cannot be installed on a phone or tablet.
2. **[Python](https://www.python.org/downloads/) 3.10 or later**, which is free. On Windows, tick "Add Python to PATH" when you install it.
3. **An AI app that can connect to tools on your computer (MCP), and an account for it.** The steps below use [Claude Desktop](https://claude.ai/download) as an example. This tool is free; please check with the AI company whether its app costs money and whether a free plan is enough.
4. **An internet connection**, for the installation and for talking to the AI.

**Helpful, but optional**

- **[Git](https://git-scm.com/downloads)** makes it quicker to download and update the tool, and can keep a history of changes to your writing data. The tool also works without it.
- **Tools for finding sources and reading scans**, such as full-text databases, dictionaries or text recognition (OCR). None of these are included, so you need to provide your own. If they can also connect to your AI app, the AI can save what it finds straight into this tool. If not, just paste your quotations to the AI.

You do not need to know how to program. You type a few commands during installation, and after that you talk to the AI in everyday language.

The tool's own labels and messages, including the progress page, are in Chinese.

## What it can keep track of

- **Progress on each paper**: which step you have reached and when you expect to finish.
- **Quotations**: the text you provide, its source and page number, and whether you have checked it.
- **Studies you have read**: references and main points.
- **Outlines**: every revision is saved as a new copy, so older ones are never lost.
- **Submissions**: where you sent a paper, on what day, and what happened. You can add journals, conferences and books yourself.
- **Where you stopped**: come back after a month and you will still know where to pick up.
- **Topics you have not started**: store them now and choose later.

You can also create a web page that shows the progress of all your papers in one place. The page is saved on your computer and opens without an internet connection.

## What using it looks like

Once it is installed, just talk to the AI in everyday language:

- "What should I work on first this week?"
- "I want to go back to the paper on Su Shi. Where did I stop?"
- "Save these three quotations. I haven't checked the page numbers yet."
- "I submitted this paper today. Please make a note of it."
- "Which journals can I submit to now?"
- "Update my progress page."

There are no commands to memorise.

## Installation

On Windows, open PowerShell. On a Mac, open Terminal. Then type the commands below.

**Step 1: Download and install**

```bash
git clone https://github.com/Taoyi-Chiang/thesis-workbench.git
cd thesis-workbench
pip install -e .
```

If you do not have Git, go to the [project page](https://github.com/Taoyi-Chiang/thesis-workbench), click the green "Code" button and choose "Download ZIP". Unzip it, then run only the last line inside that folder. Everything else the tool needs is installed automatically.

**Step 2: Create a folder for your writing**

Replace `D:/my-thesis` with the location you want, and the dates with the days you plan to start and finish.

```bash
thesis-workbench init D:/my-thesis --title "My thesis" --start 2030-01-01 --end 2031-12-31
```

If you would like to see what it looks like with some content first, use this line instead. It creates a made-up example:

```bash
thesis-workbench init D:/demo --sample
```

**Step 3: Connect Claude to the folder**

Open Claude Desktop's settings file, `claude_desktop_config.json`, and add the following. Replace `D:/my-thesis` with the location you used in step 2:

```json
{
  "mcpServers": {
    "thesis-workbench": {
      "command": "thesis-workbench",
      "args": ["serve", "--project", "D:/my-thesis"]
    }
  }
}
```

If the file already contains `mcpServers`, add only the `"thesis-workbench"` part to it.

Save the file, restart Claude, and ask it to "show me the progress of my papers". If it can answer, the tool is working.

**If Claude says it cannot find the command**, change `command` and `args` as shown below and fill in the actual location of Python on your computer:

```json
"command": "C:/path/to/python.exe",
"args": ["-m", "thesis_workbench", "serve", "--project", "D:/my-thesis"]
```

## Where your data is kept

The tool stores your data in the folder you chose, as ordinary text files that you can open in any text editor.

Please keep two things in mind:

- Whatever the AI assistant reads is sent to the AI service you use.
- If you want to back up your writing to GitHub, create a separate **private** repository for it. Do not keep it together with this tool.

## You decide where to submit

The tool does not come with a list of journals. Ask the AI to add the places you are interested in: journals, conferences, books or essay prizes. You choose the name, type, level and deadline. For example:

- "Add a place to submit: the university essay prize, deadline every May."
- "After this journal publishes a paper of mine, I have to wait a year before I submit again. Please note that."

Each place holds one paper at a time. When you have a result, the tool shows that you can submit there again. If you set a waiting period, it shows this only once the period is over.

Suggestions such as "Which journals can I submit to now?" currently cover only places whose type is `中文期刊` (Chinese-language journal) or `西文期刊` (Western-language journal). You can still record submissions and results for every other type.

## Make it fit your habits

Your folder contains a file called `rules.md`. Use it to write down your own preferences, such as your footnote style or words you want to avoid. The AI reads it before drafting an outline.

If you want the AI to revise English or French drafts, the `guides/` folder holds a set of blank forms (shared, English, French) for your own revision rules and the journal's format. After a revision, the tool compares the two versions and reports any quotation, number, or note call that changed. The comparison works even if you leave the forms blank.

Other settings and the file formats are described in the [data format guide](docs/data-format.md) (in Chinese). You do not need it for everyday use.

## License

MIT

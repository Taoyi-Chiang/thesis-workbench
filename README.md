# 論文工作台

這是一個幫你管理論文寫作的小工具，適合同時在寫學位論文、期刊論文或會議論文的人。

論文寫久了，資料很容易散掉：引文抄在一個檔案，大綱在另一個檔案，哪一篇投去哪裡、審查多久了，要翻信箱才知道。這個工具把這些東西收在你電腦上的同一個資料夾裡，再讓 AI 助理（例如 Claude）幫你查找和更新。

## 它可以幫你記什麼

- **每篇論文的進度**：寫到哪一步，預計什麼時候寫完。
- **引文**：原文、出處、頁碼，以及頁碼核對過了沒有。
- **讀過的研究**：書目和重點。
- **大綱**：每次修改都另存一份，舊的不會不見。
- **投稿**：投去哪裡、哪一天投的、結果如何。期刊、研討會、專書都可以自己加。
- **上次停在哪裡**：隔了一個月再打開，也知道從哪裡接著寫。
- **還沒動筆的題目**：先存起來，之後再挑。

你還可以產生一個網頁，把所有論文的進度放在一起看。這個網頁存在你的電腦裡，不用連網也能打開。

## 使用時像這樣

安裝好之後，直接用平常的話跟 AI 說：

- 「我這週該先做什麼？」
- 「我要繼續寫談蘇軾的那篇，上次寫到哪裡？」
- 「把這三段引文記下來，頁碼我還沒核對。」
- 「這篇今天投出去了，幫我記一下。」
- 「有哪些期刊現在可以投？」
- 「幫我更新進度網頁。」

不用背指令。

## 開始之前

你需要：

1. 一台電腦，裝好 [Python](https://www.python.org/downloads/) 3.10 或更新的版本，以及 [Git](https://git-scm.com/downloads)。
2. 一個可以連接外部工具的 AI 程式。下面以 Claude 桌面版為例。

安裝時要在終端機輸入幾行指令。Windows 請打開 PowerShell，Mac 請打開「終端機」。

## 安裝

**第一步：下載並安裝**

```bash
git clone https://github.com/Taoyi-Chiang/thesis-workbench.git
cd thesis-workbench
pip install -e .
```

**第二步：建立一個資料夾放你的論文資料**

`D:/my-thesis` 可以換成你想放的位置，日期換成你預計開始和結束的時間。

```bash
thesis-workbench init D:/my-thesis --title "我的論文" --start 2030-01-01 --end 2031-12-31
```

想先看看裝了資料的樣子，可以改用這一行，它會建立一份虛構的範例：

```bash
thesis-workbench init D:/demo --sample
```

**第三步：讓 Claude 連上這個資料夾**

打開 Claude 桌面版的設定檔 `claude_desktop_config.json`，加入下面這段，並把 `D:/my-thesis` 換成你在第二步用的位置：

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

如果設定檔裡已經有 `mcpServers`，只要把 `"thesis-workbench"` 那一段加進去。

存檔後重新啟動 Claude，問它「看一下我的論文進度」。它答得出來，就表示裝好了。

**如果 Claude 說找不到指令**，把 `command` 和 `args` 改成下面這樣，並填入你電腦上 Python 的實際位置：

```json
"command": "C:/path/to/python.exe",
"args": ["-m", "thesis_workbench", "serve", "--project", "D:/my-thesis"]
```

## 你的資料放在哪裡

這個工具把資料存在你自己選的資料夾裡，都是一般的文字檔，用記事本就能打開。

有兩件事請留意：

- AI 助理讀取的內容，會送到你使用的 AI 服務處理。
- 如果想把論文資料備份到 GitHub，請另外建一個**私人（Private）**專案來放，不要和這個工具放在一起。

## 投稿的地方由你自己決定

這個工具沒有內建期刊名單。想投哪裡，就請 AI 加進去，期刊、研討會、專書、論文獎都可以，名稱、類型、等級和截稿時間也由你自己填。例如：

- 「加一個投稿對象：校內論文獎，每年五月截止。」
- 「這本期刊刊登後，要隔一年才能再投，幫我記下來。」

同一個地方一次記一篇稿件。有結果之後，工具會標示那裡可以再投；如果設了間隔，就等時間到了才標示。

「有哪些期刊現在可以投？」這類建議，目前只會列出類型填「中文期刊」或「西文期刊」的對象，其他類型仍然可以照常記錄投稿和結果。

## 依自己的習慣調整

資料夾裡有一個 `rules.md`，可以寫下你的寫作習慣，例如註腳格式、不想用的詞。AI 幫你擬大綱之前會先讀。

其他設定和檔案格式，寫在[資料格式說明](docs/data-format.md)，一般使用時不需要看。

## English

Thesis Workbench helps you keep track of a dissertation, journal articles or conference papers. It keeps your progress, quotations, reading notes, outlines and submissions in one folder on your computer, and lets an AI assistant such as Claude look things up and update them when you ask in plain language. It can also build a web page that shows all your papers at a glance and opens without an internet connection.

You need Python 3.10 or later. Follow the commands in the installation section above; add `--sample` to `init` to try it with made-up data. The tool's own messages are in Chinese.

If you back up your thesis folder to GitHub, use a separate private repository.

## 授權 License

MIT

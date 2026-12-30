# 資料格式

這份文件寫給想直接修改檔案、或想改寫這個工具的人。一般使用請看 [README](../README.md)。

文中幾個詞的意思：「寫作單位」是一篇論文、一張海報之類要完成的東西；「投稿槽位」是一個可以投稿的地方，例如一本期刊，同時只放一篇；「證據表」是一篇論文的引文清單；「題目池」是還沒動筆的題目；「交接」是記下次從哪裡接著寫。

一個寫作專案就是一個資料夾。所有內容都是 YAML 或 Markdown，人可以直接讀、直接改，AI 透過 MCP 讀寫，git 記下每一次改動。

```
my-project/
├── workbench.yaml        專案設定：期間、容量、生產步驟、狀態、原則、流程
├── rules.md              寫作規範：AI 產出架構或寫作指引時必須遵守
├── units/                寫作單位（一篇論文、一張海報、一份資料論文）
│   └── u01/
│       ├── unit.yaml         單位本身：代號、題目、狀態、步驟、季度、擬投……
│       ├── evidence.yaml     證據表與引文
│       ├── literature.yaml   現代研究筆記（供註腳使用）
│       ├── files.yaml        稿件、文件連結、投稿紀錄、審查意見
│       ├── journal.md        工作日誌與交接紀錄
│       └── frameworks/       論文架構與寫作指引的歷次版本
│           └── 2027-01-05-架構.md
├── venues.yaml           投稿槽位（期刊、會議、專書）
├── tasks.yaml            待辦（流程建置、借書、待核、行政、寫作）
├── milestones.yaml       里程碑
├── pool/                 題目池（提案海選）
│   ├── topics.yaml           題目：代號 → title、tags、priority、gist、fields
│   ├── series.yaml           系列：代號 → name、tags、papers（每篇的代號與說明）
│   ├── tags.yaml             標籤的排序與說明（可省略）：name、lead、gap
│   └── gaps.yaml             研究空隙（可省略）：lead、items
├── workflows/            專案自己的工作流程（可省略）：用哪些檢索工具、檔案放哪裡、各步驟怎麼做
├── tools.yaml            應用工具（可省略）：MCP、技能、網站、技術與資料
├── log.jsonl             機器寫的改動紀錄，一行一筆
└── site/                 build_site 產生的檢視頁（可加進 .gitignore）
```

## workbench.yaml

| 欄位 | 說明 |
|---|---|
| `title`、`titleEn`、`owner` | 專案名稱、英文副標（可省略）與作者 |
| `start`、`end` | 專案期間，YYYY-MM-DD |
| `writingDaysPerWeek` | 每週可寫作日數 |
| `fixedDays` | 整個期間要扣掉的固定節點日數（口試、會議、搬家） |
| `revisionDaysPerUnit` | 每篇預留的修改回應日數，預設 2 |
| `steps` | 生產步驟，依序排列 |
| `stepStatus` | 完成到第幾步時的狀態（長度比 `steps` 多一） |
| `statuses` | 全部狀態 |
| `doneStatuses` | 算「寫完」的狀態 |
| `kinds` | 單位類型與預設寫作日，例如 `中文長文: 7` |
| `principles`、`pipelines`、`production`、`routine` | 規劃原則、共用流程、單篇生產流程、每月例行 |
| `calibration` | 速度校準點：`date`、`quarter`、`ok`（需寫完幾個） |
| `autoCommit` | `true` 時，每次寫入後自動 `git commit` |
| `slotPolicy` | 有空槽就投的配對規則。順序：單位自己的 `levels`（及 `excludeLevels`）→ `rules`（依單位標籤，例如 `短篇` 投三級、二級）→ `ladder`（依原擬投期刊的等級，改投同級或下一級）→ `default`。等級比對槽位 `level` 的文字，只用於中文期刊 |
| `research` | 研究輪廓，發想題目時參考：`focus`（主軸）、`field`、`languages`、`tools`（希望 AI 用來找材料的工具） |
| `topicTemplate` | 題目池每題的說明欄位，預設 `[問題, 材料, 空隙]` |

## units/&lt;id&gt;/unit.yaml

| 欄位 | 說明 |
|---|---|
| `code` | 這篇的簡短代號，自己取，例如「文章1」，不可重複 |
| `title` | 題目 |
| `status` | 狀態，取自 `statuses` |
| `steps` | 已完成的步驟（取自 `steps`）；勾選步驟時狀態會自動推算 |
| `quarter`、`baseQuarter` | 現行季度與原計畫季度，格式 `2027Q1`；`2029` 表示延到期滿之後 |
| `lang`、`kind`、`days` | 語言、類型、預估寫作日 |
| `venue` | 擬投槽位名稱（對應 `venues.yaml` 的 `name`） |
| `pipeline` | 共用流程名稱，或「單篇」 |
| `topics` | 對應題目池的代號 |
| `after` | 建議先完成的單位代號 |
| `group` | 系列或分組（可省略） |
| `handoff` | 最近一次的交接：下次從哪裡接著做 |
| `notes` | 備註 |
| `doneAt` | 第一次進入「寫完」狀態的日期，由工具填入 |

## evidence.yaml

一則引文一筆：

```yaml
- id: e001
  text: 引文原文
  work: 〈範例篇名〉
  source: 《範例文集》
  edition: （所用版本）
  juan: 卷1
  page: 頁10
  status: 待核        # 待核／已核
  use: 第二節第三段
  note: ''
  added: 2027-01-05
```

## literature.yaml

```yaml
- id: l001
  ref: 作者：〈篇名〉，《刊名》第N卷第N期（年月），頁N-N。
  point: 這篇文章的主要觀點
  use: 放在第一節註腳
  added: 2027-01-05
```

## files.yaml

`folders` 是這篇所屬的資料夾（`link_folder`），`edits` 是每次修改的紀錄（`record_edit`、`scan_files` 寫入）。稿件、筆記本（`notebooks`，.ipynb）、投影片（`slides`，.pptx）分開記，每筆附 `mtime` 與 `size`，用來判斷紀錄之後檔案是否又被改過。

```yaml
folders:
  - path: D:\稿件\文章1
edits:
  - at: 2027-02-10 14:20
    path: D:\稿件\文章1\範例稿_v3.docx
    tool: Word
    summary: 依審查意見改第二節
manuscripts:
  - path: D:\稿件\文章1\範例稿_v3.docx
    version: v3
    date: 2027-02-10
    note: 寄給指導教授的版本
links:
  - title: 架構與引文資料
    url: https://...
submissions:              # 一次投稿一筆，事件依序記在 events
  - venue: 《範例中文學報》
    submitted: 2027-03-01
    manuscriptId: '1234'
    status: 刊出            # 審查中／修改後再審／接受／刊出／退稿／撤稿
    decided: 2027-09-15
    published: 2028-06-01
    volume: '12'
    issue: '2'
    pages: 1-40
    doi: ''
    events:
      - {date: 2027-03-01, status: 審查中}
      - {date: 2027-07-20, status: 修改後再審}
      - {date: 2027-09-15, status: 接受}
      - {date: 2028-06-01, status: 刊出}
reviews:
  - date: 2027-06-01
    path: D:\稿件\審查意見.pdf
    summary: （審查意見摘要）
```

## journal.md

每次工作結束時寫一段，最新的在最下面：

```markdown
## 2027-01-05

- 完成第一節證據表，十二則引文，三則待核。
- 交接：下次從第二節第一段開始，先核《範例文集》卷1的頁碼。
```

## venues.yaml、tasks.yaml、milestones.yaml

槽位：`name`、`type`（中文期刊／西文期刊／會議／審查專書）、`time`、`level`、`current`、`currentUnit`（占用槽位的單位代號）、`status`（空槽／寫作中／待投／審查中／已接受／冷卻中）、`since`、`next`、`history`（歷次投稿與結果、卷期）。

槽位的釋出規則：

| 欄位 | 說明 |
|---|---|
| `release` | 哪個時點釋出槽位：`刊出`（預設）或 `接受` |
| `cooldownMonths` | 釋出後，同一作者要再隔幾個月才能投，例如 `12`；空白或 0 表示立即可投 |
| `availableFrom` | 由工具算出的可再投日；未到期顯示「冷卻中」，到期自動視為空槽 |

檢視頁的「可再投」與「下一步」由工具推算：前者依槽位狀態與釋出規則，後者依目前稿件的步驟與各單位的 `venue`（擬投）。`next` 只當備註顯示。

退稿與撤稿一律立即空出槽位。用 `record_submission` 記錄投稿事件，單位、投稿紀錄與槽位會一起更新；事後補填卷期或修正日期用 `update_submission`。

待辦：`id`、`title`、`type`（流程建置／借書／語言／待核／行政／寫作）、`due`、`units`、`pipeline`、`note`、`done`。

里程碑：`id`、`title`、`date`、`kind`（固定節點／截止／檢查點）、`note`、`done`。

## 題目池與標籤

每一題自己帶標籤（hashtag），標籤自由定義，一題可以有多個，第一個是主標籤：

```yaml
文章1:
  title: 「閒人」的夜晚
  tags: [唐代, 山水]
```

標籤清單由題目自動產生。總覽依主標籤分段，點任一標籤只看帶這個標籤的題目。寫作單位繼承它所屬題目的標籤（單位的 `topics` 列出題目代號；系列的每一篇以 `papers` 的代號對應同代號的單位），單位也可以有自己的 `tags`。

`pool/tags.yaml` 可以省略，只用來排標籤的順序、寫一行說明、對應研究空隙：

```yaml
- name: 唐代
  lead: ''
  gap: 唐代          # 對應 gaps.yaml 的鍵
```

改動時請用工具，相關的地方會一起更新：

| 想做的事 | 工具 |
|---|---|
| 新增或修改一題 | `upsert_topic` |
| 加上、拿掉標籤 | `tag_topics` |
| 標籤改名、合併、寫說明、排序 | `update_tag` |
| 改題目代號（單位的 topics 跟著改） | `rename_topic` |
| 改寫作單位代號（其他單位、系列、待辦、槽位跟著改） | `rename_unit`，或 `update_unit` 改 code |
| 改論文題目（舊題目記進 formerTitles；占用中的槽位、投稿紀錄跟著改；題目池中只屬於這篇的那一題也跟著改） | `update_unit` 改 title |
| 改題目池的題目（只有一個寫作單位且單位仍用舊題目時，單位跟著改） | `upsert_topic` 改 title |
| 移除一題 | `remove_topic` |

## workflows/

每個專案都可以有自己的工作流程，寫成 Markdown，開頭用 front matter 標明適用時機：

```markdown
---
name: 證據表
when: [證據表]              # 步驟名稱，或 發想、收工、核對、全部
tools: [你的檢索工具, 詞典]
summary: 一句話說明
out: 完成後得到什麼          # 可省略
---

（步驟內容）
```

`resume_unit` 依單位的下一步、`pool_context` 在發想時、`draft_context` 在寫架構或寫作指引時，會列出對應的流程名稱與摘要；AI 用 `get_workflow` 讀全文後照做。`when` 寫「全部」的流程每個步驟都會列出。工作流程跟著專案資料走，私人專案的流程不會出現在工具本身。

用 `save_workflow` 新增或修改流程，檢視頁依 `steps` 的順序排列。

## tools.yaml

```yaml
- id: g001
  name: 你的檢索工具          # 與流程的 tools 同名，才會互相連結
  kind: 本機MCP              # 類別，自由定義
  use: 用途
  how: 常用功能
  place: 位置
```

`list_toolbox` 列出工具與所用的流程，`upsert_tool` 新增或修改。改名時，各流程的工具清單一起更新。

## 題目的延伸

題目可以用 `from` 記下延伸自哪幾題，檢視頁會在母題下列出「已延伸出」的題目。`pool_context(seed=題目代號)` 會給出這一題的現況（寫作單位、證據表、架構）與已有的延伸題，供 AI 評估後續延伸；`add_candidates(parent=題目代號)` 把新提出的延伸題記在母題下。

## guides/

新專案會附一組空白表格。各語言的改稿指引，一個語言一個檔（`guides/en.yaml`、`guides/fr.yaml`），共用規則放 `guides/common.yaml`。內容自訂，`get_guide` 會原樣交給 AI。`checks` 一節由程式執行（`check_prose`）：

- `patterns`：`{id, level, regex, fix}`。`level` 為 `must`（要改）、`look`（回頭看一眼）或 `count`（只報總數）。引號內的文字不檢查。
- `rhythm`：`long_sentence`（超過幾字提醒）、`flat_run` 與 `flat_band`（連續幾句的長度相差不超過幾字時提醒）、`same_opening`（連續幾句開頭相同時提醒）。
- `features`：要和範本原文比較的詞，寫成「名稱: regex」。
- `random.share`：`plan_revision` 每次隨機抽多少比例的段落來看，預設 0.35。

### 統計與隨機分配

中文、英文、法文都能用。先把範本學者的原文存成 `guides/style/<語言>/*.txt`，每部書一個檔，段落之間空一行，再呼叫 `build_style_profile`。算出的 `guides/style/<語言>.json` 只有數字，沒有原文。原文有著作權，請把 `guides/style/*/` 寫進 `.gitignore`。檔名以 `_` 開頭的，只用來放寬正常變動的範圍，不當節奏範本。

- `plan_revision`：改稿前用。從範本裡隨機抽出五千份和稿子一樣長的文字（連續五段一組），看稿子的用詞與句長落在哪裡。同時檢驗幾十項，以 Benjamini-Hochberg 法把假警報的比例控制在5%。用得過多的詞，改幾處由範本自己的變動範圍隨機抽，改哪裡也隨機抽。`seed` 記下這次的分配，填同一個數字可以重現。
- `style_after`：改稿後用。列出回到範圍內、仍在範圍外與新出現的偏差。

稿子扣掉引文後，中文不到1500字、英文與法文不到900字時不做統計。母本太小時假警報會變多，建議每個語言至少三萬字，並放進兩位以上作者。

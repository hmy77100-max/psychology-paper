# Psychology Paper

Psychology Paper（PP）是一款面向心理学研究者的 Codex 和 Claude Code 改稿插件。你可以从一段初稿开始，和 AI 一起核对文献、复查统计结果、学习目标期刊的写法。每批改稿都能直接编辑，合稿时沿用你选定的版本。研究怎么解释、哪些修改写进终稿，由你决定。

## 改一段论文，实际能改到哪一步？

### 例一　把三篇文献写成一段有重点的综述

**作者说**　“帮我改一下这段综述。”

**原稿示意**

> Matsuda 等（2021）研究了声音从不同方向逼近时的触觉反应。Stone 等（2018）研究了视觉刺激逼近足部时的触觉反应。Serino 等（2015）比较了手部、面部和躯干的触觉反应。

**改稿候选**

> 与远离刺激相比，逼近刺激更容易引发随距离缩短而增强的触觉促进效应。无论声音从前、后、左、右哪个方位逼近，与声源较远时相比，参与者在声源较近时对胸部触觉刺激的反应都更快（Matsuda等，2021）。在足部，只有当视觉刺激向双腿逼近时，参与者的触觉反应才在近距离处加快（Stone等，2018）。不过，远离刺激的作用也取决于触觉刺激的部位。Serino等（2015）发现，声音远离身体时，声源与身体的距离仅调节手部的触觉反应，对面部和躯干未见类似作用。当手放在躯干上时，研究者也未观察到这一效应。

**为什么这样改**　读者先看到三项研究放在一起能说明什么，再看哪种条件会改变这个判断。声音与视觉、胸部与足部的区别仍然保留。最后一句交代了手的位置，避免把特定条件下的结果推广到所有手部触觉任务。

原稿为便于演示重新编写的简例，改稿节选自 Codex 综述实测。可回查 [Matsuda 等的摘要](https://pubmed.ncbi.nlm.nih.gov/34050213/)、[Stone 等的摘要](https://pubmed.ncbi.nlm.nih.gov/29098315/)和 [Serino 等的实验 3、4](https://noel-lab.org/wp-content/uploads/2024/05/serino-2015.pdf#page=4)。这三项结果本身还不能证明反应加快源于防御机制。

### 例二　五篇报告能写成五项独立研究吗？

**作者说**　“我把这篇范围综述的筛选台账也留着。你先看一下方法末尾和结果开头，我觉得这里用‘研究’来数有点别扭，讨论先别动。”

**原稿节选**

> 两个索引共检索到十二项研究，最后纳入五项独立研究。提示抽样和日记记录都有使用。

**改稿节选**

> 最终纳入五篇报告，涉及四组样本。三篇报告采用提示抽样，两篇采用每晚日记。其中一篇提示抽样报告和一篇日记报告记录了同一批参与者在同一周内的走神情况。

**为什么这样改**　核对筛选台账和提取表后，发现两篇报告共用了样本。因此可以分别说明报告数和样本数。要确定独立研究数，还要核对研究之间的对应关系。

本例来自模拟稿件的实际改稿。作者在第一份 TXT 里把方法改成“我们逐篇核对纳入报告，记录研究者如何在日常生活中测量成年人的注意走神。”后来把修改范围扩大到方法和结果两节，这句话仍逐字保留在合稿里。讨论没有改动。

### 例三　均值算对了，结论还站得住吗？

**作者说**　“这份小调查的数字好像不太对。答卷和计分说明都在，你帮我重新算一遍，留个能核对的结果，先别往稿子里写。”

**原稿**

> 九人完成问卷，休息后的恢复感平均为 3.04 分（SD = 0.28）。休息区能够提升学生的恢复感。

**作者看过复算结果后**　“就用你刚算的均值和标准差。你把结果那两句改一下，其他先别动。”

**改稿**

> 共回收 9 份问卷，其中 1 份漏答第 2 题，未计入统计。其余 8 名学生休息后的恢复感平均得分为 3.125 分（SD = 1.208）。

**为什么这样改**　模拟问卷的第三题是“我现在还是觉得筋疲力尽”。按原值计算能复现原稿的数字，按计分说明反向计分后得到上面的结果。学生只在休息后填写一次问卷，没有前测或比较组，数据能描述休息后的感受，无法据此断定休息区带来了改善。

### 怎么接着用，边界在哪里？

| 你可以这样说 | PP 能接着做什么 | 需要你决定或提供什么 |
| --- | --- | --- |
| “我想投这个刊。你看看它的综述怎么写，先别改正文。” | 对照范文，给出具体写法与适用条件，确认后保存期刊档案。 | 确认想沿用哪些经验。范文里的习惯和投稿须知分开看。 |
| “这份问卷的均值好像不对，帮我复算一下。” | 核对反向计分、缺失值与实际样本。选用均值和标准差时，可以单独记录这两个数。 | 提供获准使用的数据和计分说明。复算不代表同意更改正式结果。 |
| “我在候选里改了一句，方法前面也一起看看。” | 读取现有 TXT。扩大范围时核对手改文字，部分交叠时保留两份供你选择。 | 如果两版各有想留的句子，可以要求先看合在一起的候选。 |
| “这段可以，其他先照旧。” → “合成终稿吧。” | 先记录所选段落，再按合稿要求读取最新文字。可定位的 Word 原稿生成 DOCX 副本，文本稿可导出 TXT。 | 确认合稿范围。只在聊天里粘贴的文字还需要对应原稿和位置才能自动合稿。 |

以上是使用示例。你可以用自己的话提问。模型有时会漏掉工具调用，重要选择可以让它“读回刚才采纳的那一句”。建议引用也请对照原文核实。

## 它能帮你做什么

- **选刊与定位。** 结合你的研究设计、主要发现和目标期刊近期发表的同类文章，比较投稿方向，说明这篇稿子对该刊读者能多回答什么问题。
- **审稿与中英文修改。** 对照方法和结果，找出论证跳步或结论写得过满的句子。每批交付一份可编辑的 TXT。你可以在侧边栏直接修改里面的修改稿，同一批继续用这份文件，下一批另开一份。你要求合稿时，PP 从选定批次的文件取回最后保存的修改稿。
- **查文献与找回原文。** 为稿里的一句话找依据，回到方法段核对研究实际用了哪一版量表。你可以把选中的文献和 PDF 留到下一篇稿子用，也可以从本机 Zotero 找回当时画的那句话。
- **看数据还能回答什么。** 比如原稿只报告每个人的平均值，数据却保留了每次选择。PP 可以指出逐次记录还能回答什么、比较合适的方法，在你同意后复算原分析或试算候选模型。

**0.10.0 更新**　扩大范围时保留作者手改的文字，采纳和合稿分开处理。可以单独选用统计结果，也可以在正式建项前保存期刊写作经验。普通安装可以核查交给 PP 的检索记录。只有外部工具主动传回网页检索和打开记录时，PP 才能据此提示遗漏，插件不会自动读取浏览历史。

## 第一次怎么用

1. **安装后，在论文项目里开一个新对话。** 按你使用的平台选择安装说明。[Codex 安装](#github-distribution-and-another-codex-computer) · [Claude Code 安装](#install-from-github)
2. **把要改的段落直接贴在聊天里，也可以附上初稿或指出项目里的当前稿。** 在 Codex 里可以直接说「帮我改一下这篇文章」，也可以用 `$psychology-paper` 指名调用。在 Claude Code 里输入 `/psychology-paper:psychology-paper 帮我改一下这篇文章`。
3. **按你手头的问题接着谈。** 还没定刊时，可以先让 PP 通读，或只看你最拿不准的一段。按目标期刊通改全文时，再一起确认期刊、文章主线和篇幅。拿到建议后，像平时和合作者说话一样划定取舍就可以，例如「第二段按你说的改，第一段保留我的原话」。

## 作者使用手册

**Codex CLI 没有自动选中 PP 时**，可用 `codex features list` 查看 `omit_skill_descriptions`。若该项存在且为 `true`，可用 `codex --disable omit_skill_descriptions` 启动一次会话，让模型看到可用技能的简介。这会增加启动时的文字量，不改全局设置，也不保证模型一定调用 PP。此选项已在 CLI 0.177.1 核对。

**先用稿件副本。** PP 可以检查经它交付的候选，无法强制模型每次都调用插件，也管不到模型用其他工具直接改文件。即使模型说“检查通过”，也可能还没读过你给的论文。下面的话按需选用，用你自己的说法也可以。

**模型可能只读了部分改稿说明。** 即使已经调用 PP，模型有时也会跳过后面的要求，例如没有问你是否想保留原来的写作风格。遇到这种情况，可以直接说“请读完 PP 这次改稿的说明，保留我的语气，接着改这一段”。如果想按目标期刊的写法改，也可以直接告诉它。

### 想改论证，但不知道哪里缺证据

> 帮我改这段引言。你先看哪一步推得太快，核对我给的论文。缺直接依据时可以查公开文献。先给我 TXT 候选和修改理由，保留原稿。

只允许离线核对时，把检索那句换成“只用我给的材料，缺什么告诉我”。如果模型没进入 PP，可以用上面的 Codex 或 Claude Code 命令指名调用，再接着说你的要求。

### 拿到候选后，看一句关键的话

假设稿里写“闭卷回忆比重读更有利于一周后记住内容”。模型如果只说“调整了衔接，保留原有引文”，你可以抓住“一周后”这个细节接着问。

> “一周后”出自哪项实验？把支持这句话的原句或表格、页码或小节给我看。按它实际比较的条件，你建议我怎么写，为什么？

**核对一下，原研究是否真的比较了闭卷回忆和重读，又是否在一周后测验。** 如果只测了当场表现，可以请模型另找延迟测验的证据，或把结论限定在当场表现上。只读到作者摘要时，应标明“摘要级别支持，全文未取得”。搜索结果里的简述只能作为线索。现有依据够用就保留，不必凑引文。

### 内容定了以后想润色，或模型动了不该动的地方

- **内容与润色**　第一次说“帮我写顺一点”，PP 会先核对推论和依据。证据够用就沿用。确认这批内容后，PP 会问你要不要再顺一下语言。你同意才在原 TXT 上润色。你也可以直接让它继续下一段或合稿。明确只改错字、标点或忠实翻译时，按指定范围处理。
- **模型准备直接改原稿**　“先停下。请用 PP 另交一份 TXT，原文、修改稿和改动说明放在一起。”如果已经写回，先对照保留的原件核对差异。
- **想自己改**　“这一批继续用原来的 TXT。我会在里面改，等我说合稿再出 Word。”合稿前可让模型读回你手改的那句话，确认用的是这一版。

---

**Codex 最低建议使用配置 / Minimum recommended Codex configuration:** **GPT-5.6-Sol** (`gpt-5.6-sol`), **medium** reasoning effort（中等推理强度）. Claude Code has no evaluated model minimum yet.

Early-stage research assistant. The current release is **0.10.0**. It carries author edits across overlapping revision batches, links selected statistics to the source passage, and keeps approved journal observations available across sessions. Previous releases remain available from the [release archive](https://github.com/hmy77100-max/psychology-paper/releases).

Psychology Paper supports evidence-calibrated psychology manuscript work in Codex and Claude Code. It diagnoses the task, learns the target journal's writing style, audits the manuscript against the study design, prepares bilingual revision candidates, and supports reproducible quantitative-analysis reconstruction. Authors can keep readings across manuscripts and look up highlights in local Zotero. The plugin does not modify source data or manuscript files. A model can skip PP or use other tools to edit files directly. Work on a copy and check the cited passage before adopting a claim.

Version 0.6.0 connects understanding the research design to noticing useful information in retained data, shares analysis contracts and controlled statistical helpers across the existing modules, and packages the same five Skills for Claude Code. Existing installations need an explicit update. Author decisions govern analysis adoption and manuscript changes; no fixed argument or preferred model is imposed.

The author accepted two ordinary-request simulations on 2026-11-15 and seven additional boundary scenarios on 2026-11-16, covering five experimental designs, an empirical literature review and a theoretical review. These observed Codex sessions support the accepted assistance behavior, not every method's numerical accuracy or other models' performance. Claude Code business-effect evaluation is deferred by the author; release checks cover basic plugin discovery and loadability without paid model calls. Historical failures and the scope of these checks remain documented in [the validation record](docs/validation/global-statistics-cc.md).

## Minimum performance for author-facing work

The project owner set **GPT-5.6-Sol at medium reasoning effort** as the minimum performance benchmark for author-facing work. The benchmark concerns what an author experiences on an ordinary request. For example, when an author keeps consulting one paper, the assistant should answer the research question first, notice when keeping the paper would help, and offer to save the available version. The author chooses what to keep. A successful save leaves a record the author can retrieve in another project.

In the observed Sol session, the assistant offered after its first substantive answer, waited for consent, and saved the selected PDF. The recovered copy matched the original. GPT-5.6-Terra (medium) answered all three research questions in its own case and loaded the reminder, but never offered to save the paper. The owner marked that initiative behavior below the benchmark. GPT-6-Luna (medium) also missed the offer in its tested case. These observations cover the personal-library task. Other modules and models need their own evidence for claims about performance.

## Implemented modules

- `psychology-paper`: routes the request and maintains authorization boundaries.
- `journal-fit-style`: profiles the manuscript, evaluates journal fit, and learns journal writing patterns at light or deep depth.
- `evidence-audit`: reviews the paper with design-appropriate checks, targeted external-source verification, and evidence-grounded advice within the requested scope/risk threshold.
- `manuscript-writing`: prepares section-specific Chinese, English, or bilingual candidates within the author's scope and the available evidence.
- `analysis-adapter`: supports method review, authorized candidate computation, formal analysis and verification through a shared analysis contract; preserves separate computation, result-adoption and manuscript-editing decisions.

One module is primary for each task. Other modules receive only the smallest necessary handoff, preferably a file path and exact location rather than duplicated manuscript text.

## Review evidence support

Review-only requests go directly to `evidence-audit`, including whole-paper review. Existing article/journal profiles and project memory are reused selectively; no second journal-positioning workflow or mandatory project setup is introduced. Six internal responsibilities organize review, not six new agents or Skills. The model remains responsible for scientific judgment and may recommend a different journal, argument, analysis or experiment; the author chooses adoption.

For material external questions the model uses available browsing/retrieval tools to check original sources, versions and applicability. It records inspected support, competing evidence and access limits. Offline requests and unavailable full texts produce bounded findings. The author can save a selected candidate for use in another project.

The optional `python -X utf8 scripts/review_evidence.py --record -` command reads a JSON evidence note from stdin and checks provenance-field completeness without writing files. `record_complete` never means scientific verification. Review ends at feedback; a later editing request asks full versus targeted revision only when scope is unspecified, then follows the existing revision workflow. Agreement with advice alone does not start editing.

Review responsibilities and external evidence support are implemented. Methods review and quality/continuity guidance now cover: unit/analysis comparability, error-versus-gap classification, duplicate/conflict reconciliation and evidence-based closure/reopening. `scripts/review_quality.py --record -` optionally checks model-authored issue records without writing state or making scientific judgments. Records can remain in the conversation and reuse existing project memory. Contribution/journal comparison (step 4) now distinguishes official requirements, observed publication practices and model inference while preserving confirmed context. Revision advice (step 5) organizes meaningful options by benefits, unresolved evidence, feasibility and dependencies. These are conditional review resources, not repeated positioning, a decision engine or automatic editing. All six planned responsibilities now have an initial implementation; longitudinal real-manuscript evaluation remains future work.

## GitHub distribution and another Codex computer

For a first installation, download the [0.10.0 ZIP](https://github.com/hmy77100-max/psychology-paper/releases/download/v0.10.0/psychology-paper-0.10.0.zip) and extract it to a permanent folder. With a Codex CLI that supports the bundled marketplace, run these commands from that folder.

```sh
codex plugin marketplace add .
codex plugin add psychology-paper@psychology-paper-github
codex plugin list --marketplace psychology-paper-github
```

Open a new task after installation. PP checks the literature records it receives. Checking for omitted papers from web search also requires a host that explicitly passes search and open events to PP. An ordinary installation has no automatic access to those events.

For a separate marketplace you manage yourself, the following options apply.

- A private GitHub repository may store the source. A second computer must have permission to clone that repository.
- A public GitHub repository may store the same source after the portability and privacy checks pass.
- The plugin may run on another computer with Codex by cloning it into a configured local marketplace and installing it through the Codex plugin command.

PP runs inside Codex or Claude Code. Keep your manuscripts, project files and research data outside the public plugin repository.

On the destination computer, create or choose a local marketplace root, clone the repository into its plugin directory, and make sure the marketplace manifest points to `./plugins/psychology-paper`:

```powershell
git clone https://github.com/hmy77100-max/psychology-paper.git "<marketplace-root>\plugins\psychology-paper"
codex plugin marketplace add "<marketplace-root>"
codex plugin add psychology-paper@<marketplace-name>
```

The marketplace manifest is `<marketplace-root>\.agents\plugins\marketplace.json`. Its marketplace name supplies `<marketplace-name>`. A private GitHub repository requires Git authentication before cloning; a public repository does not. Start a new Codex task after installation so the newly installed Skills are discovered.

## Claude Code

### Install from GitHub

In Claude Code (including the VS Code extension), run these commands one at a time:

```text
/plugin marketplace add hmy77100-max/psychology-paper
/plugin install psychology-paper@psychology-paper-github
```

Choose the user scope for access across projects. Open a new Claude Code session in your paper project. Type `/psychology-paper:psychology-paper` and add your request to start. Sending that request uses your model account.

To install and inspect the plugin from a terminal, run:

```sh
claude plugin marketplace add hmy77100-max/psychology-paper
claude plugin install psychology-paper@psychology-paper-github
claude plugin details psychology-paper
```

The details command lists the installed skills without sending a prompt. Launch `claude` from the project directory when you are ready to work.

### Load a local copy for one session

The repository contains a minimal Claude Code manifest at `.claude-plugin/plugin.json`. Claude Code uses the existing root `skills/` directory by default, sharing the five Skills, resource manifests and Python helpers with Codex. The wrapper adds no agents, hooks, permission presets or duplicated Skill tree. Codex-specific interface metadata stays in `.codex-plugin/plugin.json`. Both manifests declare version `0.10.0`.

From the cloned repository root, use an installed Claude Code CLI for local manifest validation:

```powershell
claude --version
claude plugin validate . --strict
```

Load the cloned or extracted plugin in a fresh Claude Code session:

```powershell
claude --plugin-dir "."
```

To inspect the loaded component inventory without a model call:

```powershell
claude --plugin-dir "." plugin details psychology-paper
```

Claude Code 2.1.312 has discovered all five Skills from this shared tree using that command. The shared Python loader and method-contract query are also checked locally; earlier CC host attempts exercised resource loading and calculations, with successes and failures recorded separately. These facts establish the bounded loading/entry support, not consistent scientific reasoning or equivalent business performance across hosts. No paid CC model evaluation is required for this release. Python and any optional statistics dependencies must be available in the user's environment; the plugin does not install them automatically.

The wrapper follows the official [plugin manifest reference](https://code.claude.com/docs/en/plugins-reference). The [GitHub marketplace](.claude-plugin/marketplace.json) points to this same plugin at the repository root.

## Deterministic resource loading

Every implemented Skill loads internal rules through `scripts/load_skill_resources.py`. The caller selects logical Manifest groups; the loader resolves exact declared paths relative to its installed plugin root and includes only that Skill's `always_load` resources plus the selected groups.

Runtime loading never enumerates directories, guesses similar filenames, or falls back to repository-wide search. Unknown selectors and invalid paths fail as bounded plugin-integrity errors. The loader returns the selected resources in full, with duplicate paths removed. `--describe` reports character counts for each instruction body and their sum. Callers can set an explicit limit with `--max-chars`. Build-time tests separately verify that every Manifest-declared resource exists.

Example:

```powershell
python -X utf8 .\scripts\load_skill_resources.py --skill manuscript-writing --select axes.task.local-edit --select axes.language.english --select axes.section.discussion
```

## Candidate output

For English manuscript revision, the default TXT order is:

1. Original English
2. Revised English
3. Chinese Translation

For Chinese manuscript revision, the required order is complete original Chinese, revised Chinese, and necessary notes. Chinese-to-English work includes the Chinese source, revised English, and a Chinese back-translation. Full manuscripts are processed in argument-complete logical units (which may cross layout paragraphs). The author may reply in their own words; no approval command or candidate-ID syntax is required.

## Author-led revision and literature support

Choose a literature source for the author's question. Crossref resolves DOI metadata, OpenAlex traces citations, and Europe PMC locates passages in covered open articles. PubMed filters health research by MeSH topic and publication type. arXiv retrieves computational-methods preprints, including a specified version. Start with a compact shortlist and retrieve details for selected papers. For Chinese scale adaptations and theses, the host browser can search CNKI when the site is accessible. The personal library can identify the copy the author recorded as read.

Results from different indexes can be compared locally. Matching records share one entry in the shortlist, with each source identified. Related preprints and conflicting citations stay visible for the author's decision. Ask “Save the second paper under sample-size justification” or, in a later chat, “Find the paper I kept on sensitivity analysis.” The personal library is created on first save at `~/PsychologyPaper/literature.sqlite3` and retains the edition, attachment and reading location. With Zotero desktop open and local communication enabled, the plugin can also return highlighted text, a separate comment and a link to that PDF annotation. [Library commands](skills/psychology-paper/references/literature-library.md)

When an author keeps coming back to a paper, Psychology Paper can offer to keep it for another project. The author chooses whether to save the citation or include an available PDF. The save receipt identifies the local library and what it kept. The library uses the author's disk space and requires no database server.

The author chooses the argument, theoretical role and revision order in the target journal's context. The plugin supplies sources, recommendations and consistency checks, not a compulsory paper outline. Body-first revision can reduce summary rework when it fits the author's plan; it is not a prerequisite for drafting or adopting an abstract. Stage checks report pending synchronization as `stage_notes`, while actual source, candidate and authorization errors remain blocking. Adopting one unit never approves the others; later content changes still invalidate dependent summaries. Recommendations compare relevant journal research and direct field predecessors; fit is not a novelty claim.

Introduction work prioritizes evidence supporting the research-question and hypothesis chain. Each recommended source needs a specific claim, verified support, evidence distance, incremental value, claim ceiling and deletion impact. Necessary caveats serve the chain without suppressing contradictory evidence. Existing search authorization is reused; citation adoption remains a separate author decision.

`scripts/revision_check.py` checks actual files, not caller-supplied success flags:

```powershell
python -X utf8 scripts/revision_check.py candidate --save --project-root "C:\path\to\project" --record "candidate-record.json"
python -X utf8 scripts/revision_check.py preflight --project-root "C:\path\to\project"
python -X utf8 scripts/revision_check.py stage --project-root "C:\path\to\project" --section introduction
```

These are internal commands. The assistant prepares the candidate record. Use the same `--project-root` (default current directory) for loading and delivery. Ordinary local, section and full revisions automatically load literature support. Supply the original instruction with `--author-request`. Use `shared_loads.candidate_format` for the record format and `conditional_loads.literature_support` for the inline `evidence_review` contract.

First edits include literature support, even for vague requests to improve the prose. Keep typo and punctuation corrections within the original passage (`internal`). For faithful `axes.task.translation`, use `--language-only-request`. Offer a language pass after content approval. On assent, load `axes.task.confirmed-polish` with `--confirmed-batch`, `--content-confirmation` and `--language-only-request`. Supply the same arguments on staged reads. Pass `language_entry` and `language_only_request` to the checker, plus `content_confirmation`, `batch_path` and the latest `expected_sha256` for polishing. The entry is tied to the current TXT. An open evidence question still needs review.

For a pasted passage in a standalone folder, send `source_text`, `display_text` and `evidence_review` as UTF-8 JSON to `candidate --save --record -`. First ordinary direct loads with an author instruction can list up to eight PDF names from the top level of the working folder. The loader does not open the PDFs.

For a manuscript lookup use `python -X utf8 scripts/literature_query.py --query "public terms" --brief --for-passage`. Supply the exact original passage via local stdin. Only the public query goes to the index. PP tracks the returned `paper_ids` across searches for this passage. A general lookup without this option stays independent. Host web searches require the assistant to supply the paper list in `search.hits`. The candidate checker matches each entry to a located reading or an explicit access barrier and checks the proposed sentence against the revised body. The receipt counts distinct readings by access level. The author chooses which papers to cite.

The CLI uses `psychology-paper-<user digest>/scope.sqlite3` in the system temporary directory. It stores digests of the session, workspace, instruction (or empty marker), scoped passage and paper identifiers with 24-hour expiry. Each table ignores expired rows and clears them on its next registration. Hosts without a session ID share scope within one workspace. PP cannot authenticate an author's words, observe unreported external calls, verify a quotation or judge the scientific inference.

Load `conditional_loads.revision_checks` for full-mode preflight, budgets and decisions. Full-mode acceptance binds the standard project file, approved journal profile, actual source hash, author-confirmed framing and adopted counted baseline. After counted adoption, refresh the derived baseline before accepting another candidate. By default, candidate checks and decision proposals are read-only. Stage notes are planning advice, not a compulsory drafting sequence. Initialization/legacy structural validation alone does not mean full-revision readiness.

In projects and standalone folders, `candidate --save` writes the checked bytes to one editable TXT per batch and returns its path, SHA-256 and exact `display_text`. A successful `candidate` check without `--save` returns `CHECKED_ONLY` and creates no file. For reviewer comments, show the returned `display_text` verbatim in chat with the plain filename and no download link. Otherwise, give a short receipt linking the TXT.

Projects also register the batch's source range, TXT path and revised-text heading. Read back the author's sidebar edits before updating that file. When the author asks to assemble the final manuscript, `decision --save --intent AUTHORIZE_MERGE` records the scope and actual reply, and `decision --intent MERGE_CONFIRMED` reads the selected passages for export. A completed project preflight returns the TXT candidate as the next action.

Task-scoped bilingual sync checks observed Chinese and English versions under standing authorization. It generates corresponding English candidates after an in-scope change; it is not a background watcher, automatic adoption or Word overwrite.

## Efficient resource execution

### Version 0.5.2: optional theory reasoning and source attribution

Journal contribution planning, evidence review and manuscript writing can select the same `shared_loads.theory_reasoning` resource for assumptions, competing predictions and interpretation. `shared_loads.theory_examples` is separate and optional. The agent judges need from the task; keywords and a fixed writing sequence are not required. Examples preserve synthetic facts and illustrate author choices, not mandatory paragraph patterns. These resources are absent from default loads.

Literature support and contribution planning reuse the existing targeted external-verification resource without invoking a full review. Source-specific claims receive brief original evidence and locators, keeping the actual version used distinct from its earlier developers and adapters. When only an abstract is available, retain useful affirmative recommendations with an abstract-level/full-text-unavailable label; adoption and further checking remain the author's decision. A source note is not a manuscript outline or proof that the scientific inference is correct. Version 0.5.2 also bundles a blue-teal and gold quill for the plugin listing and composer. Installing the release is separate from merging source.

### Version 0.5.1: shared author guidance and resource reuse

Router, direct writing and review entries use one short author-led core. It replaces overlapping stance instructions; section guidance describes what to consider without fixing paragraph order or adding a defensive conclusion. Scientific wording changes receive the necessary in-scope verification, not an automatic new audit workflow. Detailed prose diagnostics remain optional. The author decides substantive direction; factual accuracy and manuscript-file protection remain intact.

Keep ordinary bounded loads for short tasks. Do not create a staged-read cycle solely to avoid a short repeated prompt: plan and receipt metadata also cost context. When already using staged preparation, V2 receipts can reuse unchanged complete resources across modules and selector changes within one valid read context. Reuse existing content across subsequent paragraphs without calling the loader again merely to demonstrate that it was read.

### Version 0.5.0 writing and collaboration additions

Focused `conditional_loads.prose_diagnostics` adds concrete repairs, protections against over-editing and sample-based author-voice observations to manuscript-writing. It preserves the full source comparison, logical units, citations and statistical reporting; observations become lasting style rules only after explicit author approval. See [third-party notice](THIRD_PARTY_NOTICES.md).

The router's `conditional_loads.collaboration` handles explicitly requested perspectives, mixed feedback and revision-milestone checks. Names are configurable; there is no mandatory four-role exchange or independent agent panel. Existing project records retain scoped decisions, rejections, supersession and unresolved evidence separately. State is reported saved only after readback; revision completion requires checking the actual candidate against applicable decisions, not merely having discussed them.

These additions require installing version 0.5.0; merging source alone does not refresh an existing installation. See [pre-release validation scope](docs/validation/writing-collaboration.md).

Use the loader's `--list-selectors` for exact keys and `--describe` for per-resource counts and hashes. When an explicit limit is supplied, the description also identifies the first resource exceeding it. For an optional multi-stage read, `--plan` groups whole resources by core, task axes and selected conditional/shared groups without duplicate core output.

Example of planning the three supplementary groups implicated in the capacity failure (include the applicable task/language/section axes when planning a whole writing task):

```powershell
$stageArgs = @('--skill', 'manuscript-writing', '--context-id', 'current-task-read-1', '--select', 'conditional_loads.bilingual_sync', '--select', 'conditional_loads.revision_checks', '--select', 'conditional_loads.literature_support')
python -X utf8 .\scripts\load_skill_resources.py @stageArgs --plan
python -X utf8 .\scripts\load_skill_resources.py @stageArgs --stage 0
# After actually reading the complete output, record its explicit attestation.
python -X utf8 .\scripts\load_skill_resources.py @stageArgs --stage 1 --receipts '<task-temp>\resource-reads.json'
# Continue the remaining stage IDs from the plan; attest each complete read.
python -X utf8 .\scripts\load_skill_resources.py @stageArgs --check-coverage --receipts '<task-temp>\resource-reads.json'
```

When a delivery includes unread resources, it contains `content` and a `receipt_template` with `read_complete: false` and `output_ref: null`. Only after reading the entire untruncated output may the assistant append that template to the existing task-local JSON list, set `read_complete: true`, and name the actual output in `output_ref`. V2 templates include the originating skill, selectors and plugin root; their `resources` cover only bodies actually delivered. Retain earlier receipts for reused resources. The script never writes or confirms receipts itself. This internal bookkeeping imposes no response format or approval step on the author.

V2 receipts are validated by rebuilding their origin against the same context and plugin root, including the original manifest and resource hashes. The loader reuses only identical resource paths, hashes and lengths; unchanged resources can carry over to a new module or selector list. Legacy receipts remain valid only for their original plan. Lost context or changed origin files invalidates reuse; start with current instructions. Earlier ordinary loads cannot be silently converted into staged receipts.

Missing predecessors still block later stages. `load_stage` reports newly delivered `chars`, complete `stage_chars`, and `reused_chars`; a fully covered stage returns `ALREADY_ACKNOWLEDGED`, empty content and a null template, which must not be appended as a receipt. Coverage returns exit 1 / `INCOMPLETE` for pending reads, or exit 0 / `ACKNOWLEDGED` for complete caller attestations. It does not verify the output reference, comprehension, selection sufficiency, author approval or manuscript quality. See [author-led core validation](docs/validation/author-led-core.md) for scope and measured costs.

Failures return exit 2 with `ARGUMENT_ERROR`, `RESOLUTION_ERROR`, `BUDGET_EXCEEDED` or `READ_RECEIPT_INVALID`. Stop the failed invocation and correct its specific cause. Budget failure can transition to a metadata stage plan; it cannot justify raising the limit, guessing selectors or dropping required rules. Retain the simpler ordinary load for small tasks. See [stage validation](docs/validation/resource-stages.md) for verified scope and limitations.

Reuse source-hashed extraction records while returning to originals for disputed evidence. Ordinary prose does not require a fixed multi-agent team or repeated status polling. Do not economize by removing original comparison or factual verification.

See [0.4.0 validation and boundaries](docs/validation/author-led-workflow.md). Installing/updating the plugin in Codex is separate from merging the GitHub source.

## Project state

Long manuscript, reanalysis, revision, and submission tasks may use a small `.psychology-paper/PROJECT.md` state file. It records only the current authoritative manuscript, confirmed journal, approved decisions, authoritative analysis source, unresolved issues, and next step. It is not a copy of the chat or a version archive.

Create state only with explicit confirmation:

```powershell
python -X utf8 .\scripts\init_project.py --project-root "C:\path\to\manuscript-project" --manuscript "C:\path\to\manuscript-project\paper.docx" --confirm-create
python -X utf8 .\scripts\validate_project.py --project-root "C:\path\to\manuscript-project"
```

The template never overwrites an existing project state.

Initialize an analysis registry only after entering project mode:

```powershell
python -X utf8 .\scripts\analysis_registry.py init --project-root "C:\path\to\manuscript-project" --confirm-create
python -X utf8 .\scripts\analysis_preflight.py --spec "C:\path\to\analysis-spec.json"
```

Choose the intent first: `METHOD_REVIEW` needs no dataset or formal source; `CANDIDATE_ANALYSIS` may compute within authorized data/output scope while documenting scientific assumptions; `FORMAL_ANALYSIS` requires the adopted specification and one authoritative source; `VERIFICATION` checks that specification without replacing its authority. Candidate computation does not require prior adoption of every field interpretation or a formal software choice. Ambiguity that prevents meaningful computation still needs resolution.

The original six Python helpers remain descriptive statistics, scale scoring, Welch and Student independent-samples t tests, paired t tests, and Pearson correlation. The release also offers an **optional local R adapter**, through the same `methods`, `preflight` and `run` interface:

| Family | Direct scope | Outside this implementation |
| --- | --- | --- |
| ANOVA | Between-subject, complete repeated and mixed factorial designs; II/III sums of squares; explicit GG/HF/none; specified conditional comparisons | Automatic trial aggregation or incomplete within-person designs; ANCOVA uses regression |
| Regression | OLS/conventional or HC3; binomial logit and Poisson ML; explicit factors, interactions, binomial denominators and log offsets | Automatic selection, penalized models, unlisted distributions |
| Mixed models | Gaussian LMM, binomial/Poisson GLMM; crossed/grouped intercepts and slopes; ML/REML where applicable; constrained ML nested fixed-effect tests | GAMM, Bayesian/nonlinear models, residual AR structures; uncorrelated categorical slopes |
| Mediation/moderation | Independent-observation simple/parallel continuous mediation with percentile bootstrap; moderation reuses supported regression families and specified slopes/comparisons | General causal mediation, serial/multilevel mediation, all PROCESS templates, moderated mediation |
| CFA/SEM | Single-group CFA/basic recursive SEM; continuous ML/MLR, explicit FIML; ordered WLSMV with complete observations | Multigroup invariance, growth/mixture/multilevel/Bayesian SEM, automatic path changes |

Query one method, for example `python -X utf8 scripts/analysis_runner.py methods --method linear_mixed`, for its small field contract. Only the selected R module and method resource are loaded. Dependencies are checked, never installed automatically; see `requirements-statistics-r.json` for the tested local profile. A new environment requires its own dependency and numerical checks. The default six-method Python profile is unchanged.

New analysis opportunities arising after inspecting results are exploratory. Existing prior-plan replication, correction and sensitivity work retain their documented origins; adoption does not turn an exploratory result into a prespecified one. Runs, failures and interruptions stay in their existing candidate output directories. The summary counts observed attempts and distinct specifications; unobserved history, options merely considered and author adoption are not inferred. No model is selected because it produces significance.

Windows PowerShell (using an already prepared project environment):

```powershell
$env:PSYCHOLOGY_PAPER_RSCRIPT = 'C:\path\to\project-R\bin\Rscript.exe'
$env:R_LIBS_USER = 'C:\path\to\project-R-library'
python -X utf8 scripts/analysis_runner.py preflight --spec 'C:\project\analysis-spec.json'
python -X utf8 scripts/analysis_runner.py run --spec 'C:\project\analysis-spec.json'
```

macOS/Linux bash or zsh:

```bash
export PSYCHOLOGY_PAPER_RSCRIPT="$(command -v Rscript)"
export R_LIBS_USER="$HOME/project-r-library"
python3 -X utf8 scripts/analysis_runner.py methods --method linear_mixed
python3 -X utf8 scripts/analysis_runner.py preflight --spec "$HOME/project/analysis-spec.json"
python3 -X utf8 scripts/analysis_runner.py run --spec "$HOME/project/analysis-spec.json"
```

These commands are usage examples, not evidence of macOS/Linux acceptance. Numerical validation so far is local Windows work; CI configuration is separate from an executed CI result. Method learning and external-analysis registration remain available beyond the direct methods. Runtime preflight checks actual inputs, dependencies and output scope; results remain candidates until author adoption. See [the validation record](docs/validation/global-statistics-cc.md) for reference calculations and limits.

## Validation

Run the regression suite:

```powershell
python -X utf8 -m unittest discover -s tests -v
```

Run the official Skill and plugin validators:

```powershell
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-creator\scripts\quick_validate.py" ".\skills\psychology-paper"
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-creator\scripts\quick_validate.py" ".\skills\journal-fit-style"
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-creator\scripts\quick_validate.py" ".\skills\evidence-audit"
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-creator\scripts\quick_validate.py" ".\skills\manuscript-writing"
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\skill-creator\scripts\quick_validate.py" ".\skills\analysis-adapter"
python -X utf8 "$env:USERPROFILE\.codex\skills\.system\plugin-creator\scripts\validate_plugin.py" "."
```

These checks validate structure and declared workflow behavior. They do not by themselves prove that the workflow performs correctly on a real manuscript.

## Development policy

Full review now judges the current submitted manuscript (or the current approved manuscript in a project), independently of older profiles and prior approval. It covers contribution, applicable sections, competing explanations and prioritized advice. Explicit screening, local and incremental requests remain bounded; a requested deep review of unchanged text is not reduced to a diff. No issue-count quota applies. See `docs/validation/review-depth.md` for checks and remaining behavioral validation.

Every later behavior or rule change begins with a failing automated test or scenario. Implement the smallest change that makes it pass, then run the complete regression suite. Local manuscript edits remain candidate-only. Direct document patching stays disabled until the separate write-safety stage is approved.

## Stage boundary

Statistical support is active through `analysis-adapter` under intent-specific authorization and evidence requirements. Candidate calculation, formal-source adoption and manuscript editing remain separate decisions; neither a successful calculation nor adoption authorizes a manuscript write. Targeted literature verification is available inside read-only evidence review. Systematic literature mapping, formal reviewer-response workflows, submission checks, and document patching remain deferred.

## License

MIT License. See `LICENSE`.

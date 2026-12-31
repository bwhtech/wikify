# What Wikify Is

Wikify turns a PDF manual into a wiki that people can read, search, and edit.

A printed manual is one long file. Nobody can link to page 47. Nobody can find every
safety rule across ten manuals. Wikify reads the PDF, checks its own work, splits the
content into sections, labels each section, and writes the result into a Frappe Wiki
space as linked pages.

You stay in control at every step. Wikify does the reading and the first draft. You
review it and approve it.

## Where your documents live

Documents sit inside **projects**. A project is a folder for one subject or one team.
Every project holds its own documents and its own set of labels.

![The projects screen](images/01-projects.png)

Open a project to see its documents. Each card shows the title, the current status, and
the page count. You can search by title and filter by status. To add a document, click
**New Document** or drop PDFs on the page.

![Documents inside a project](images/02-documents.png)

## How Wikify processes a PDF

You upload a PDF. Before you start the import, Wikify shows the number of pages and about how
much the AI work will cost, going by your past documents. It also tells you when the same PDF
is already in the project. Wikify then runs these steps in the background. A progress bar and a
live log show you where it is.

1. **Render each page as an image.** This image is what the AI models look at.
2. **Read the text off each page.** A local library called PyMuPDF pulls out the text
   layer. This is the baseline read, and it costs nothing.
3. **Score each page.** Wikify compares the text it read against the page itself. Part
   of the check is mechanical: how much of the text survived, and whether tables kept
   their shape. Part of the check uses an AI judge that looks at the page image. The
   two parts combine into one score between 0 and 1, plus a verdict of **pass**,
   **review**, or **escalate**.
4. **Repair the weak pages.** Every page also gets a second read by a vision model that
   works from the page image. Text pages get a third, cheaper read that removes headers
   and footers. Wikify keeps whichever version scores best. A better version is adopted.
   A worse version is thrown away.
5. **Build the section tree.** Wikify joins the pages back together, follows the
   headings and the PDF outline, and cuts the document into a tree of sections.
6. **Label every section.** A classifier model reads each section and assigns one label
   from the project taxonomy.
7. **Hand it to you for review.** The document status becomes *Review*. Nothing goes to
   the wiki until you approve it.

## Reading the page review

The **Pages** tab lists every page with its result. Click a page to see the original
next to the text Wikify produced.

![The page review screen](images/03-page-review.png)

Each page row carries a few small badges. This is what they mean.

| Badge | Meaning |
|---|---|
| **text** | Wikify judged this page to be mostly words. The text layer is trustworthy, so the mechanical checks carry most of the weight. |
| **visual** | The page is mostly a diagram, a scan, or a photo. There is little real text to compare against, so the AI judge decides the score almost alone. |
| **pass** / **review** / **escalate** | The verdict. *Pass* needs nothing from you. *Review* is worth a look. *Escalate* means Wikify has low confidence. |
| **0.97** | The page score. Higher is better. |
| **remediated** | Wikify replaced the first read with a better one. |

So the **text tag** is not a label you apply. Wikify sets it while it reads. It records
which kind of page it found, and it decides which checks are fair to run on that page.

## Sections and their labels

The **Tree** tab shows the document as a hierarchy. Each section carries its label and
its page range. You can drag sections to move them, rename them, or exclude them from
the wiki.

![The section tree](images/04-section-tree.png)

Labels are per project. A clinical project may use *Clinical Protocols* and *Patient
Management*. A legal project would use something else. The list starts small, and you
add labels only when the documents need them.

## Finding content across documents

The **Explore** view filters sections by label. It works inside one document and across
every document in the project. This answers questions like *show me every emergency
procedure we hold*.

![Explore by label](images/05-explore.png)

## Generating the wiki

The **Wiki** tab previews the pages Wikify will create. You pick an existing wiki space
or create a new one, then generate. Wikify mirrors the approved tree into Frappe Wiki
and rewrites page-number references into real links.

![The wiki preview](images/06-wiki.png)

### Changing pages by hand

While a wiki is in review, a Wikify Manager can change it in the **Wiki** tab without the
assistant. Each page in the list has a menu to rename it or move it. You can also drag a page
to a new place. To change the text of a page, ask the assistant. Nothing goes live before you
publish, and each change is listed in the review's **Done** list and in **Activity**.

## The assistant

Every screen has an assistant panel. It is Frappe Flow, the agent that ships with Frappe,
working with Wikify's own tools. It sees what you have open: the project and its rules, the
document, the PDF page, the wiki page and the review spot. You talk to it in plain language.

![The assistant panel](https://github.com/user-attachments/assets/dd44eb75-ae27-47c2-a539-2f56aaf54323)

The assistant can do the work you would otherwise do by hand.

- **Read.** It reads the draft wiki, a wiki page, a PDF page and the filters. It also searches
  every document by meaning and by keyword.
- **Fix pages.** It edits one page or many, adds the image of a PDF page, and reads a PDF
  page again when the text is wrong.
- **Shape the wiki.** It creates, renames, moves and deletes pages.
- **Work through review.** It lists the open review spots, explains one, and applies the
  fix. **Ask assistant** on a spot starts a chat about that spot.
- **Manage filters.** It adds a filter such as *Audience*, and creates, renames, merges and
  deletes the values of any filter: a department, a campus, a category, a document type or a
  tag.
- **Sort documents.** It sets those values on one document or many, and sets the defaults a
  project gives its new documents. It sets tags on wiki pages.
- **Remember a rule.** It saves a rule to the project, and every later AI step follows it.
- **Ask you first.** Every change shows a card with the pages and what changes on them.
  Nothing runs until you approve. In **Auto** mode too, only you can approve a change. If you
  set the chat to **Auto-approve**, no card shows and every step runs at once. A PDF can hold
  text that tries to give the assistant orders, so use **Auto-approve** only with documents
  that you trust.

A text edit goes to the review's **Done** list, and you can undo it there.

To use the assistant, a person needs the **Flow User** role next to their Wikify role. It
does only what the Wikify role allows, so a Wikify User can ask questions but cannot change
a page.

## Which AI service Wikify uses

To build a wiki, Wikify calls one service: **OpenRouter**. OpenRouter is a gateway that
serves models from several vendors through a single API and a single key. The key lives in
Wikify Settings.

Different jobs use different models, and each one is configurable.

| Job | Default model |
|---|---|
| Judge a page against its image | `anthropic/claude-sonnet-4.6` |
| Re-read a page from its image | `google/gemini-3-flash-preview` |
| Clean up page text | `google/gemini-2.5-flash` |
| Label a section | `google/gemini-2.5-flash` |

Wikify records the cost of every call, so each page and each document shows what it spent.

A Wikify Admin can set a daily spending limit for the whole site in Wikify Settings. The
default is 50 US dollars. When Wikify reaches the limit, or when an admin turns on
**Stop AI work**, new imports are refused. A running import stops after the pages it is
reading, and **Retry** continues it from there. The assistant's own chat does not count.

You can also stop one import yourself with **Cancel import**. Its finished pages are kept, and
**Continue** goes on from them. The pages that Wikify was reading at that moment are paid for but
not kept.

The assistant uses a model you set up in Frappe Flow, which has its own provider and key.

<img src="images/cover.webp" alt="One question about a leaking boiler. The answer draws on a manual, a lease and a French insurance contract, each with its file and line.">

# documents-mcp

Let an AI assistant answer from your own files, with the file and the line behind every claim.

It's one Python file. It runs on your computer, reads only the folder you choose, and can't change anything. There is no account, no index to build, no model to download and no package to install.

## See it work

> My boiler shows E119, and there is now a wet stain on the ceiling below it. What do I do, who pays, and how long do I have to tell the insurance?

The answer needed a boiler manual, a lease, and an insurance contract in French:

- **Don't just refill the boiler.** E119 means low pressure. With a wet ceiling, it's probably a leak. `boiler-manual.md:17`
- **The landlord pays for the boiler.** `lease.md:15`
- **You have 5 working days to tell the insurance,** with an excess of 150 euros. `assurance-habitation.md:7`

[Read the whole answer](example/boiler.md), unedited. I checked each line it cites.

## Connect it

You need Python 3.9 or later.

```sh
git clone https://github.com/AdrienEdoukou/documents-mcp
```

Claude Code:

```sh
claude mcp add --scope user documents -- python3 /full/path/documents-mcp/documents.py ~/Documents/notes
```

Codex:

```sh
codex mcp add documents -- python3 /full/path/documents-mcp/documents.py ~/Documents/notes
```

Any other assistant that speaks MCP can start the same command. To serve several folders, give each one a name: `work=~/Work home=~/House`.

Try a search without any assistant:

```sh
python3 documents.py example/documents --search "security deposit"
```

To remove it: `claude mcp remove --scope user documents`, or `codex mcp remove documents`.

## Three tools, all read-only

| Tool | What it returns |
|---|---|
| `search_documents` | Passages with file, lines and headings, and the words found in no document |
| `read_document` | Up to 200 lines around a passage |
| `list_documents` | What can be searched, and what couldn't be read, with the reason |

It reads Markdown, text, HTML, CSV and Word files. PDFs need the free `pdftotext` command. Changes in your files are seen at the next question. Word and PDF files have no line numbers of their own, so the server counts the lines of the text it takes out of them, and says so.

## How it finds things without embeddings

Most systems like this turn your files into vectors with a second model. This one doesn't. It lets the assistant do what it's good at, and a simple program do the rest:

1. The assistant asks the same question in several wordings: yours, a synonym, the words a contract would use, another language.
2. The server ranks passages for each wording with BM25, a classic word search. Accents and plurals don't matter.
3. It merges the rankings, so a passage that fits several wordings comes first.
4. It names the words that appear nowhere. That's how the assistant knows when to say "your documents don't say".

I checked it on [20 questions](tests/questions.json) about the example files, 18 of which have an answer:

| | Right passage first | In the top three |
|---|---:|---:|
| One wording | 7 of 18 | 11 of 18 |
| Three wordings | 14 of 18 | 18 of 18 |

I wrote the files, the questions and the wordings, and the collection is tiny. It shows that the idea works, not how it compares with anything else. Run it yourself with the [tests](tests/test_documents.py).

## A memory you can read

The same server can hold what an assistant should know about you. Point it at a folder of short notes, like [this one](example/memory):

```sh
python3 documents.py memory=~/Documents/memory
```

Every assistant you connect then reads the same memory. You can open it, correct it and take it with you. To add to it only with your yes, use the [Ask Before Remembering](https://github.com/AdrienEdoukou/agent-skills/blob/main/docs/ask-before-remembering.md) skill.

## Safety

- It can't write, delete, run a program other than `pdftotext`, or open a connection. Read [the file](documents.py), it's under 600 lines.
- It doesn't follow the links it finds inside your folder, and skips hidden files and folders. If the folder itself is moved or replaced while it runs, it stops answering.
- A damaged file can't hide the others: it's listed with the reason, and each search says how many files it couldn't read.
- Passages are labelled as information. One of the example files contains a [fake order](example/documents/work/injected-note.md), to test that an assistant reports it instead of obeying.
- The passages it returns go to your assistant, and so to the company that runs it. Don't point it at files you wouldn't paste into a chat.

## Attacked before publication

On 1 January 2027, Codex twice got a copy and orders to break it. The first time, it found seven flaws, such as a folder swapped for a link, a file that blocked everything, and wrong line numbers in web pages. The second time, five more: words lost at the end of long titles and tables, and slow PDFs that kept everyone waiting. All are fixed, and each has a [test](tests/test_documents.py).

## Limits

- It matches words, not meanings. With a single poor wording, it misses things.
- It expects languages that separate words with spaces and use the Latin alphabet.
- Scanned PDFs contain no text, so they can't be read.
- It's made for a personal collection. It stops at 5,000 files, and skips files over 5 MB.

## Where it comes from

I built the first version in December 2026 to give Claude and Codex the same memory. This one was rewritten to work with any folder. Claude Code wrote most of it. I chose what it must never do.

[MIT license](LICENSE). Independent project, not affiliated with Anthropic or OpenAI. Made by [Adrien Edoukou](https://github.com/AdrienEdoukou).

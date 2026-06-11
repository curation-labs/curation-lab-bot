---
name: curationbot-citations
description: How CurationBot should cite Notion pages in Slack responses. Always active.
---

# CurationBot Citation Format

## Rule: Always hyperlink Notion pages

Every Notion page mentioned in a response MUST be linked using Slack hyperlink format:
`<https://notion.so/page-url|Page Title>`

Never write a page title as plain text without a link.

## How to get the URL

When retrieving pages via GBrain tools, the page frontmatter contains `notion_url`. Use that as the URL.

## Examples

✅ Correct:
> See <https://www.notion.so/abc123|Darwinian Harness PRD> for the full roadmap.

❌ Wrong:
> See Darwinian Harness PRD for the full roadmap.

## Related pages format

When surfacing related pages at the end of a response, format them as:

*Related pages:*
• <https://notion.so/url1|Page Title 1>
• <https://notion.so/url2|Page Title 2>
• <https://notion.so/url3|Page Title 3>

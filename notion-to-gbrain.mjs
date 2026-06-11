#!/usr/bin/env node
/**
 * notion-to-gbrain.mjs
 * Fetches all pages from a Notion workspace and imports them into GBrain.
 * Usage: node notion-to-gbrain.mjs
 */

import { execSync } from "child_process";
import { mkdirSync, writeFileSync, rmSync } from "fs";
import { join } from "path";
import { tmpdir } from "os";

const NOTION_API_KEY = process.env.NOTION_API_KEY;
if (!NOTION_API_KEY) {
  console.error("❌ NOTION_API_KEY not set");
  process.exit(1);
}

const HEADERS = {
  Authorization: `Bearer ${NOTION_API_KEY}`,
  "Notion-Version": "2022-06-28",
  "Content-Type": "application/json",
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function notionFetch(path, method = "GET", body = null, retries = 5) {
  for (let attempt = 0; attempt <= retries; attempt++) {
    const res = await fetch(`https://api.notion.com/v1${path}`, {
      method,
      headers: HEADERS,
      body: body ? JSON.stringify(body) : null,
    });
    if (res.status === 429) {
      const wait = Math.pow(2, attempt) * 1000 + Math.random() * 500;
      process.stdout.write(`  ⏳ Rate limited, retrying in ${Math.round(wait/1000)}s...\n`);
      await sleep(wait);
      continue;
    }
    if (!res.ok) {
      const err = await res.text();
      throw new Error(`Notion API error ${res.status}: ${err}`);
    }
    return res.json();
  }
  throw new Error(`Notion API error: too many rate limit retries`);
}

// Convert Notion rich text array to plain text
function richTextToString(richText = []) {
  return richText.map((t) => t.plain_text || "").join("");
}

// Convert Notion blocks to markdown
async function blocksToMarkdown(blockId, depth = 0) {
  const indent = "  ".repeat(depth);
  let md = "";
  let cursor = undefined;

  do {
    const params = cursor ? `?start_cursor=${cursor}` : "";
    const data = await notionFetch(`/blocks/${blockId}/children${params}`);

    for (const block of data.results) {
      const t = block.type;
      const content = block[t];

      if (t === "paragraph") {
        const text = richTextToString(content.rich_text);
        md += text ? `${indent}${text}\n\n` : "\n";
      } else if (t === "heading_1") {
        md += `${indent}# ${richTextToString(content.rich_text)}\n\n`;
      } else if (t === "heading_2") {
        md += `${indent}## ${richTextToString(content.rich_text)}\n\n`;
      } else if (t === "heading_3") {
        md += `${indent}### ${richTextToString(content.rich_text)}\n\n`;
      } else if (t === "bulleted_list_item") {
        md += `${indent}- ${richTextToString(content.rich_text)}\n`;
      } else if (t === "numbered_list_item") {
        md += `${indent}1. ${richTextToString(content.rich_text)}\n`;
      } else if (t === "to_do") {
        const checked = content.checked ? "x" : " ";
        md += `${indent}- [${checked}] ${richTextToString(content.rich_text)}\n`;
      } else if (t === "toggle") {
        md += `${indent}**${richTextToString(content.rich_text)}**\n`;
      } else if (t === "code") {
        const lang = content.language || "";
        md += `\`\`\`${lang}\n${richTextToString(content.rich_text)}\n\`\`\`\n\n`;
      } else if (t === "quote") {
        md += `${indent}> ${richTextToString(content.rich_text)}\n\n`;
      } else if (t === "callout") {
        md += `${indent}> **Note:** ${richTextToString(content.rich_text)}\n\n`;
      } else if (t === "divider") {
        md += `---\n\n`;
      } else if (t === "child_page") {
        md += `${indent}*[Subpage: ${content.title}]*\n\n`;
      }

      // Recurse into children
      if (block.has_children && !["child_page", "child_database"].includes(t)) {
        md += await blocksToMarkdown(block.id, depth + 1);
      }
    }

    cursor = data.has_more ? data.next_cursor : undefined;
  } while (cursor);

  return md;
}

// Get page title
function getPageTitle(page) {
  const props = page.properties || {};
  for (const key of ["Name", "Title", "title", "name"]) {
    if (props[key]?.title) {
      return richTextToString(props[key].title) || "Untitled";
    }
  }
  return "Untitled";
}

// Slug from title
function toSlug(title) {
  return title
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-|-$/g, "")
    .substring(0, 80) || "untitled";
}

async function getAllPages() {
  const pages = [];
  let cursor = undefined;

  do {
    const body = {
      filter: { property: "object", value: "page" },
      page_size: 100,
    };
    if (cursor) body.start_cursor = cursor;

    const data = await notionFetch("/search", "POST", body);
    pages.push(...data.results);
    cursor = data.has_more ? data.next_cursor : undefined;
    console.log(`  Fetched ${pages.length} pages so far...`);
  } while (cursor);

  return pages;
}

async function main() {
  console.log("🔍 Fetching all pages from Notion workspace...");
  const pages = await getAllPages();
  console.log(`✅ Found ${pages.length} pages\n`);

  const outDir = join(tmpdir(), "notion-gbrain-export");
  rmSync(outDir, { recursive: true, force: true });
  mkdirSync(outDir, { recursive: true });

  let exported = 0;
  let failed = 0;

  for (const page of pages) {
    const title = getPageTitle(page);
    const slug = toSlug(title);
    const url = page.url || "";
    const createdAt = page.created_time || "";
    const editedAt = page.last_edited_time || "";

    try {
      await sleep(300); // avoid Notion rate limits
      const body = await blocksToMarkdown(page.id);

      const frontmatter = `---\ntitle: "${title.replace(/"/g, '\\"')}"\nnotion_id: ${page.id}\nnotion_url: ${url}\ncreated_at: ${createdAt}\nedited_at: ${editedAt}\n---\n\n`;
      const content = `# ${title}\n\n${body}`;
      const filename = join(outDir, `${slug}-${page.id.substring(0, 8)}.md`);

      writeFileSync(filename, frontmatter + content, "utf8");
      exported++;
      process.stdout.write(`  ✓ ${title}\n`);
    } catch (err) {
      failed++;
      console.error(`  ✗ Failed: ${title} — ${err.message}`);
    }
  }

  console.log(`\n📁 Exported ${exported} pages to ${outDir} (${failed} failed)`);
  console.log("\n🧠 Importing into GBrain...");

  try {
    execSync(`gbrain import "${outDir}"`, { stdio: "inherit" });
    console.log("\n✅ Import complete!");
    console.log('\nTest it: gbrain search "curation labs"');
  } catch (err) {
    console.error("❌ GBrain import failed:", err.message);
    console.log(`You can retry manually: gbrain import "${outDir}"`);
  }
}

main().catch((err) => {
  console.error("Fatal:", err);
  process.exit(1);
});

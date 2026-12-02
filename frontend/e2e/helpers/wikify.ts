import path from "node:path";
import type { Api, Row } from "./api";
import { FIXTURE_PDF } from "./env";
import { uploadFile } from "./upload";
import { waitForValue } from "./wait";

export const PARSE_TIMEOUT = 600_000;

export type SectionRow = {
	name: string;
	title: string;
	parent_source_section: string | null;
	sort_order: number;
	level: number;
	is_group: number;
	include_in_wiki: number;
	section_type: string | null;
	wiki_document: string | null;
	page_start: number;
	page_end: number;
	lft: number;
	markdown: string;
};

export async function createProject(api: Api, projectName: string): Promise<string> {
	return api.call("wikify.api.projects.create_project", { project_name: projectName });
}

export async function findProject(api: Api, projectName: string): Promise<string | undefined> {
	const rows = await api.getList("Wikify Project", {
		filters: { project_name: projectName },
		limit: 1,
	});
	return rows[0]?.name;
}

export async function startImport(
	api: Api,
	{
		title,
		project,
		pdf = FIXTURE_PDF,
		fileName,
	}: { title: string; project: string; pdf?: string; fileName?: string },
): Promise<string> {
	const uniqueName =
		fileName ||
		`${path.basename(pdf, ".pdf")}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}.pdf`;
	const fileUrl = await uploadFile(api, pdf, { fileName: uniqueName });
	return api.call("wikify.api.imports.start_import", { pdf_file_url: fileUrl, title, project });
}

export async function waitForImport(
	api: Api,
	importName: string,
	status: string | string[],
	timeout = PARSE_TIMEOUT,
) {
	await waitForValue(api, "Wikify Import", importName, "status", status, {
		timeout,
		interval: 5_000,
	});
	return api.getValue<Row>("Wikify Import", importName, [
		"status",
		"stage_label",
		"error",
		"source_document",
		"wiki_space",
	]);
}

export async function sectionRows(api: Api, sourceDocument: string): Promise<SectionRow[]> {
	return api.getList<SectionRow>("Source Section", {
		filters: { source_document: sourceDocument },
		fields: [
			"name",
			"title",
			"parent_source_section",
			"sort_order",
			"level",
			"is_group",
			"include_in_wiki",
			"section_type",
			"wiki_document",
			"page_start",
			"page_end",
			"lft",
			"markdown",
		],
		orderBy: "lft asc",
	});
}

export async function findSection(
	api: Api,
	sourceDocument: string,
	title: string,
): Promise<SectionRow> {
	const section = (await sectionRows(api, sourceDocument)).find((row) => row.title === title);
	if (!section) throw new Error(`No section titled "${title}" in ${sourceDocument}`);
	return section;
}

export async function pageRows(api: Api, sourceDocument: string): Promise<Row[]> {
	return api.getList("Source Page", {
		filters: { source_document: sourceDocument },
		fields: [
			"name",
			"page_no",
			"verdict",
			"composite",
			"canonical_composite",
			"canonical_source",
			"canonical_markdown",
		],
		orderBy: "page_no asc",
	});
}

// Copies the rows server side and builds the clone its own draft wiki, as the parse job does.
export async function cloneImport(
	api: Api,
	sourceImport: string,
	{ title, project }: { title: string; project: string },
): Promise<{ import: string; sourceDocument: string; wikiSpace: string }> {
	const clone = await api.call("wikify.tests.e2e_support.clone_import", {
		source_import: sourceImport,
		title,
		project,
	});
	return { import: clone.import, sourceDocument: clone.source_document, wikiSpace: clone.wiki_space };
}

export type WikiPage = {
	name: string;
	title: string;
	content: string;
	is_group: number;
	parent_wiki_document: string;
	is_published: number;
};

// Every page and group of a draft wiki, below its root group.
export async function wikiPages(api: Api, wikiSpace: string): Promise<WikiPage[]> {
	const root = await api.getValue("Wiki Space", wikiSpace, "root_group");
	const { lft, rgt } = await api.getValue("Wiki Document", root, ["lft", "rgt"]);
	return api.getList<WikiPage>("Wiki Document", {
		filters: { lft: [">", lft], rgt: ["<", rgt] },
		fields: ["name", "title", "content", "is_group", "parent_wiki_document", "is_published"],
		orderBy: "lft asc",
	});
}

// A leaf page with some text and a title no other page has, so a prompt can name it.
export async function textPage(api: Api, wikiSpace: string): Promise<WikiPage> {
	const pages = await wikiPages(api, wikiSpace);
	const page = pages.find(
		(row) =>
			!row.is_group &&
			(row.content || "").length > 200 &&
			pages.filter((other) => other.title === row.title).length === 1,
	);
	if (!page) throw new Error(`No text page in ${wikiSpace}`);
	return page;
}

export function escapeRegExp(text: string): string {
	return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

// Two parses of the same PDF differ in headings, captions and even tree shape, so specs pick
// sections by position, never by title or page number: the children of the widest section.
export async function outline(api: Api, sourceDocument: string) {
	const rows = await sectionRows(api, sourceDocument);
	const childrenOf = (parent: SectionRow) =>
		rows.filter((row) => row.parent_source_section === parent.name);
	const topLevel = rows.filter((row) => !row.parent_source_section);
	const root = rows.reduce<SectionRow | undefined>(
		(best, row) => (!best || childrenOf(row).length > childrenOf(best).length ? row : best),
		undefined,
	);
	const children = root && childrenOf(root).length >= topLevel.length ? childrenOf(root) : topLevel;
	if (children.length < 3) {
		const shape = rows.map((row) => [row.title, row.parent_source_section]);
		throw new Error(`Unexpected section tree for ${sourceDocument}: ${JSON.stringify(shape)}`);
	}
	return { rows, root: children === topLevel ? undefined : root, children };
}

export async function findFigure(
	api: Api,
	sourceDocument: string,
	{ fromPage = 1, toPage = Infinity, plainCaption = false } = {},
) {
	for (const page of await pageRows(api, sourceDocument)) {
		if (page.page_no < fromPage || page.page_no > toPage) continue;
		for (const [, caption, url] of (page.canonical_markdown || "").matchAll(
			/!\[([^\]]*)\]\(([^)]*)\)/g,
		)) {
			if (caption && !(plainCaption && caption.includes('"'))) {
				return { page: page.name as string, pageNo: page.page_no as number, caption, url };
			}
		}
	}
	throw new Error(`No figure on pages ${fromPage}-${toPage} of ${sourceDocument}`);
}

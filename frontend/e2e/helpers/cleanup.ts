import type { Api } from "./api";
import { waitFor } from "./wait";

const BUSY = ["Processing"];

// The search-index rebuild that follows a parse can still hold row locks, so retry deadlocks.
async function tryDelete(api: Api, doctype: string, name: string, attempts = 4): Promise<void> {
	for (let attempt = 1; attempt <= attempts; attempt++) {
		try {
			await api.delete(doctype, name);
			return;
		} catch (error) {
			const message = (error as Error).message;
			if (attempt < attempts && /HTTP 508|Deadlock|modified/i.test(message)) {
				await new Promise((resolve) => setTimeout(resolve, 3_000 * attempt));
				continue;
			}
			console.warn(`cleanup: could not delete ${doctype} ${name}: ${message}`);
			return;
		}
	}
}

export async function deleteByPrefix(
	api: Api,
	doctype: string,
	titleField: string,
	prefix: string,
): Promise<string[]> {
	const rows = await api.getList(doctype, { filters: { [titleField]: ["like", `${prefix}%`] } });
	for (const row of rows) await tryDelete(api, doctype, row.name);
	return rows.map((row) => row.name);
}

// Deleting the newest import reverts the naming series, so a still-queued job would parse the next
// import that reuses its name. Wait for the job to finish first.
export async function waitForIdle(
	api: Api,
	importName: string,
	timeout = 1_200_000,
): Promise<void> {
	await waitFor(
		() => api.getValue("Wikify Import", importName, "status"),
		(status) => !BUSY.includes(status),
		{ timeout, interval: 5_000, label: `${importName} idle` },
	).catch((error) => console.warn(`cleanup: ${error.message}`));
}

// One server call removes the import with its document, draft wiki, decisions and logs.
export async function deleteImport(api: Api, importName: string): Promise<void> {
	await waitForIdle(api, importName);
	await api
		.call("wikify.tests.e2e_support.delete_import", { import_name: importName })
		.catch((error) => console.warn(`cleanup: delete_import ${importName}: ${error.message}`));
}

async function deleteByFilter(
	api: Api,
	doctype: string,
	filters: Record<string, any>,
): Promise<void> {
	const rows = await api.getList(doctype, { filters });
	for (const row of rows) await tryDelete(api, doctype, row.name);
}

export async function deleteWikiSpace(api: Api, wikiSpace: string): Promise<void> {
	await tryDelete(api, "Wiki Space", wikiSpace);
}

// Runs once, in the teardown. Deleting imports mid-run reverts the IMP- naming series, so a new
// import reuses a deleted one's name and job id, and its parse job never runs.
export async function deleteTestProjects(api: Api, prefix: string): Promise<void> {
	const strays = await api.getList("Wikify Import", {
		filters: { import_title: ["like", `${prefix}%`] },
	});
	for (const imp of strays) await deleteImport(api, imp.name);
	const projects = await api.getList("Wikify Project", {
		filters: { project_name: ["like", `${prefix}%`] },
	});
	for (const project of projects) {
		const imports = await api.getList("Wikify Import", { filters: { project: project.name } });
		for (const imp of imports) await deleteImport(api, imp.name);
		await deleteByFilter(api, "Wikify Ask Session", { project: project.name });
		await deleteByFilter(api, "Wikify Agent Session", { project: project.name });
		await tryDelete(api, "Wikify Project", project.name);
	}
	const spaces = await api.getList("Wiki Space", {
		filters: { space_name: ["like", `${prefix}%`] },
	});
	for (const space of spaces) await deleteWikiSpace(api, space.name);
}

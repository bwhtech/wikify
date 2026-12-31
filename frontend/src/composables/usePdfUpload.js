// The single upload path behind both batch surfaces — the drop zone on the document
// list and the multi-select dialog. frappe-ui's <FileUploader> is click-only and
// single-file, so files go up one request each with a small concurrency cap, then one
// `start_imports` call.
import { computed, ref, watch } from "vue";
import { call, getConfig, toast } from "frappe-ui";
import { sizeLimitMessage } from "@/utils/fileSize";
import { serverMessage } from "@/utils/format";
import { plural } from "@/utils/plural";
import { failedUploads } from "@/utils/uploadSummary";
import { NO_CONNECTION, uploadPdf } from "@/utils/uploadPdf";

// Parallel XHRs. A 20-file drop shouldn't open 20 sockets at once.
const CONCURRENCY = 3;
// The same limit as MAX_BATCH in wikify/api/imports.py.
const MAX_BATCH = 25;
// The length of a Data field in Frappe.
export const MAX_TITLE = 140;

let seq = 0;

function isPdf(file) {
	return file.type === "application/pdf" || /\.pdf$/i.test(file.name || "");
}

/** The title of a document until the user gives it another one. */
export function titleFor(file) {
	const name = (file.name || "").replace(/\.pdf$/i, "").trim();
	return name.slice(0, MAX_TITLE);
}

export function usePdfUpload() {
	// { id, name, title, status: pending|uploading|uploaded|error, progress, file_url, uploadId, error, isBadFile, isSent, isStarted, isDiscarded, file, abort }
	const rows = ref([]);
	const uploading = computed(() =>
		rows.value.some((r) => r.status === "pending" || r.status === "uploading")
	);
	const starting = computed(() => rows.value.some((r) => r.isSent));
	// Why the last `start_imports` failed.
	const error = ref("");

	// A bad file stays in the queue to show its error, but it can never become a document.
	const usable = computed(() => rows.value.filter((r) => !r.isBadFile));
	const uploaded = computed(() => rows.value.filter((r) => r.status === "uploaded"));

	/** Queue `File`s from an <input multiple> or a drop event. Non-PDFs are dropped. */
	function addFiles(fileList) {
		const files = Array.from(fileList || []);
		const pdfs = files.filter((file) => isPdf(file) && !isQueued(file));
		const added = pdfs.slice(0, Math.max(0, MAX_BATCH - usable.value.length));
		warnAboutSkipped(files.filter((file) => !isPdf(file)));
		warnAboutCopies(files.filter(isQueued));
		if (added.length < pdfs.length) {
			const extra = plural(pdfs.length - added.length, "PDF was", "PDFs were");
			toast.warning(`You can add ${MAX_BATCH} PDFs at a time. ${extra} left out.`);
		}
		if (added.length) {
			error.value = "";
			dropFixed(added.map((file) => file.name));
			rows.value.push(...added.map(newRow));
		}
		return added.length;
	}

	/** A file sent twice is imported and paid for twice. */
	function isQueued(file) {
		const isSame = (other) =>
			["name", "size", "lastModified"].every((key) => other[key] === file[key]);
		return rows.value.some((row) => row.status !== "error" && isSame(row.file));
	}

	/** A new copy takes the place of the file that failed. When nothing in the queue can be
	 *  imported, the new files take the place of all of it. */
	function dropFixed(names) {
		const isUseless = !usable.value.length;
		const isFixed = (row) => row.status === "error" && (isUseless || names.includes(row.name));
		rows.value = rows.value.filter((row) => !isFixed(row));
	}

	function removeRow(id) {
		drop(rows.value.filter((r) => r.id === id));
		rows.value = rows.value.filter((r) => r.id !== id);
		if (!uploaded.value.length) error.value = "";
	}

	function renameRow(id, title) {
		rows.value.find((r) => r.id === id).title = title;
	}

	function removeRefused() {
		rows.value = usable.value;
	}

	async function uploadRow(row) {
		row.status = "uploading";
		row.progress = 0;
		row.error = "";
		const tooLarge = sizeLimitMessage(row.file, getConfig("maxFileSize"));
		if (tooLarge) return refuse(row, tooLarge, true);
		try {
			const onProgress = (percent) => (row.progress = percent);
			const file = await uploadPdf(row.file, onProgress, row.abort.signal);
			row.file_url = file.file_url;
			row.uploadId = file.name;
			if (row.abort.signal.aborted) return discard([row]);
			row.status = "uploaded";
		} catch (failure) {
			if (row.abort.signal.aborted) return;
			const message = failure.text || serverMessage(failure);
			refuse(row, withoutFileName(message, row.name), failure.isBadFile);
		}
	}

	function refuse(row, message, isBadFile) {
		row.status = "error";
		row.error = message;
		row.isBadFile = isBadFile;
	}

	/** A bad file is not sent again. */
	function canSend(row) {
		return row.status === "pending" || (row.status === "error" && !row.isBadFile);
	}

	/** Upload the waiting row with this id, or every waiting row, `CONCURRENCY` at a time.
	 *  Never rejects: a failed row is marked and left in the queue. */
	async function uploadWaiting(id) {
		const waiting = rows.value.filter((row) => canSend(row) && (!id || row.id === id));
		waiting.forEach((row) => (row.status = "pending"));
		const worker = async () => {
			while (waiting.length) {
				const row = waiting.shift();
				// Another pass can have taken this row, or the user can have removed it.
				if (row.status === "pending" && !row.abort.signal.aborted) await uploadRow(row);
			}
		};
		await Promise.all(Array.from({ length: CONCURRENCY }, worker));
	}

	const upload = (id) => askBeforeReload(() => uploadWaiting(id));

	/** Resolves when no upload is waiting or running. */
	function settled() {
		return new Promise((resolve) => {
			if (!uploading.value) return resolve();
			watch(uploading, () => resolve(), { once: true });
		});
	}

	/** Create and enqueue an import for each uploaded row. Returns the new names, or [] with
	 *  `error` set. The rows stay until `clearStarted`, so the caller can show the documents first. */
	async function start(project) {
		// Two passes can end close together, and a file sent twice is imported and paid for twice.
		const batch = uploaded.value.filter((r) => !r.isSent);
		if (!batch.length) return [];
		batch.forEach((r) => (r.isSent = true));
		const files = batch.map((r) => ({
			file_url: r.file_url,
			title: r.title.trim() || titleFor(r.file),
			// The same on every try, because a start can be saved while its answer is lost.
			request_key: `${r.uploadId}:${project}`,
		}));
		error.value = "";
		try {
			const request = () => call("wikify.api.imports.start_imports", { files, project });
			const names = await askBeforeReload(request);
			batch.forEach((r) => (r.isStarted = true));
			return names;
		} catch (failure) {
			batch.forEach((r) => (r.isSent = false));
			discard(batch.filter((r) => r.abort.signal.aborted));
			error.value = startFailure(failure);
			return [];
		}
	}

	/** The queue goes out of sight, so say that the work does not stop. */
	function sayItGoesOn() {
		const count = usable.value.filter((r) => r.status !== "error").length;
		toast.info(`Uploading ${plural(count, "PDF")}. The import starts after that.`);
	}

	/** For a user who left: import what arrived, and say the rest in toasts. */
	async function startAway(project) {
		const names = await start(project);
		if (names.length) toast.success(`${plural(names.length, "document")} queued`);
		else if (error.value) toast.error(error.value);
		const failed = failedUploads(rows.value);
		if (failed) toast.error(failed);
		cancel();
	}

	function clearStarted() {
		rows.value = rows.value.filter((r) => !r.isStarted);
	}

	/** Stop the uploads and delete what arrived, but keep the rows on screen. */
	function cancel() {
		drop(rows.value);
	}

	function reset() {
		cancel();
		rows.value = [];
		error.value = "";
	}

	return {
		rows,
		usable,
		uploading,
		starting,
		error,
		addFiles,
		removeRow,
		renameRow,
		removeRefused,
		upload,
		settled,
		start,
		startAway,
		sayItGoesOn,
		clearStarted,
		cancel,
		reset,
	};
}

/** Nobody needs these rows any more. One that is being sent goes on, and `start` deletes it if
 *  that fails. */
function drop(rows) {
	rows.forEach((row) => row.abort.abort());
	discard(rows);
}

/** Take uploads back. The server keeps a file that an import uses, so a lost answer is safe. */
function discard(rows) {
	const unused = rows.filter((row) => row.uploadId && !row.isSent && !row.isDiscarded);
	if (!unused.length) return;
	unused.forEach((row) => (row.isDiscarded = true));
	const files = unused.map((row) => row.uploadId);
	call("wikify.api.imports.discard_files", { files }).catch(() => {});
}

let running = 0;

/** Work can go on after its page is gone, so the warning belongs to the work. */
async function askBeforeReload(work) {
	if (!running++) window.addEventListener("beforeunload", preventUnload);
	try {
		return await work();
	} finally {
		if (!--running) window.removeEventListener("beforeunload", preventUnload);
	}
}

function preventUnload(event) {
	event.preventDefault();
}

function newRow(file) {
	return {
		id: ++seq,
		name: file.name,
		title: titleFor(file),
		status: "pending",
		progress: 0,
		file_url: null,
		uploadId: null,
		error: "",
		isBadFile: false,
		isSent: false,
		isStarted: false,
		isDiscarded: false,
		file,
		abort: new AbortController(),
	};
}

function warnAboutSkipped(files) {
	if (!files.length) return;
	const skipped = files.length === 1 ? files[0].name : plural(files.length, "file");
	toast.warning(`Only PDFs can be imported. Skipped ${skipped}.`);
}

function warnAboutCopies(files) {
	if (!files.length) return;
	const copies = files.length === 1 ? `${files[0].name} is` : `${files.length} PDFs are`;
	toast.info(`${copies} already in the list.`);
}

/** The queue shows the name above the message, so the message does not repeat it. */
function withoutFileName(message, name) {
	return message.startsWith(`${name} `) ? `This file${message.slice(name.length)}` : message;
}

function startFailure(failure) {
	if (failure instanceof TypeError) return NO_CONNECTION;
	return serverMessage(failure) || "The server could not start the import. Try again.";
}

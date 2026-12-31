const KB = 1024;
const MB = KB * 1024;

export function formatBytes(bytes) {
	if (bytes >= MB) return `${Number((bytes / MB).toFixed(1))} MB`;
	if (bytes >= KB) return `${Math.round(bytes / KB)} KB`;
	return `${bytes} B`;
}

/** Why the file is too large to upload, or "" when it fits or there is no limit. */
export function sizeLimitMessage(file, limit) {
	if (!limit || file.size <= limit) return "";
	return `This file is ${formatBytes(file.size)}; the limit is ${formatBytes(limit)}.`;
}

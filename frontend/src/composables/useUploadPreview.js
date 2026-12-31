import { computed, nextTick, shallowRef, watch } from "vue";
import { until } from "@vueuse/core";
import { useCall } from "frappe-ui";
import { importEstimate } from "@/utils/importEstimate";

/** Pages, copies in the project and the AI cost of uploads, read before the import starts.
 *  `getUploads` returns File names, or [] while there is nothing to read yet. */
export function useUploadPreview(getUploads, getProject) {
	// useCall keeps the last answer while it loads and when the connection drops, so the answer is
	// shown only for the uploads and the project it was made for.
	let asked = {};
	const answered = shallowRef({});
	const request = useCall({
		url: "/api/v2/method/wikify.api.imports.preview_uploads",
		method: "GET",
		immediate: false,
		onSuccess: () => (answered.value = asked),
	});
	const files = computed(() => {
		const found = request.data?.files || {};
		if (answered.value.project === getProject()) return found;
		return Object.fromEntries(
			Object.entries(found).map(([name, { pages }]) => [name, { pages }])
		);
	});
	const copies = computed(() => getUploads().flatMap((name) => files.value[name]?.copy || []));
	const summary = computed(() => {
		if (request.data && answered.value.uploads === getUploads().join()) {
			const pages = getUploads().length > 1 ? request.data.pages : null;
			return importEstimate(pages, request.data.estimate);
		}
		return request.loading ? "Estimating the AI cost" : "Could not estimate the AI cost.";
	});

	watch([() => getUploads().join(), getProject], () => {
		const uploads = getUploads();
		if (!uploads.length) return;
		// A newer request aborts this one, and `summary` tells the user about a failure.
		asked = { uploads: uploads.join(), project: getProject() };
		request.submit({ files: uploads, project: getProject() }).catch(() => {});
	});

	/** Resolves when the preview of the current uploads has arrived or failed. */
	async function settled() {
		await nextTick();
		await until(() => request.loading).toBe(false);
	}

	return { files, copies, summary, settled, loading: computed(() => request.loading) };
}

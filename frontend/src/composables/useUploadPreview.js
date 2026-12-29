import { computed, nextTick, watch } from "vue";
import { until } from "@vueuse/core";
import { useCall } from "frappe-ui";
import { importEstimate } from "@/utils/importEstimate";

/** Pages, copies in the project and the AI cost of uploads, read before the import starts.
 *  `getUploads` returns File names, or [] while there is nothing to read yet. */
export function useUploadPreview(getUploads, getProject) {
	const request = useCall({
		url: "/api/v2/method/wikify.api.imports.preview_uploads",
		method: "GET",
		immediate: false,
	});
	const files = computed(() => request.data?.files || {});
	const copies = computed(() => getUploads().flatMap((name) => files.value[name]?.copy || []));
	const summary = computed(() => {
		if (getUploads().every((name) => files.value[name]))
			return importEstimate(request.data?.pages || 0, request.data?.estimate);
		return request.loading ? "Estimating the AI cost" : "Could not estimate the AI cost.";
	});

	watch([() => getUploads().join(), getProject], () => {
		const uploads = getUploads();
		if (!uploads.length) return;
		// A newer request aborts this one, and `summary` tells the user about a failure.
		request.submit({ files: uploads, project: getProject() }).catch(() => {});
	});

	/** Resolves when the preview of the current uploads has arrived or failed. */
	async function settled() {
		await nextTick();
		await until(() => request.loading).toBe(false);
	}

	return { files, copies, summary, settled, loading: computed(() => request.loading) };
}

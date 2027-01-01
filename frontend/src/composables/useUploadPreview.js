import { computed, nextTick, shallowRef, watch } from "vue";
import { until } from "@vueuse/core";
import { useCall } from "frappe-ui";

/** Pages of uploads and their copies in the project, read before the import starts.
 *  `getUploads` returns File names, or [] while there is nothing to read yet. */
export function useUploadPreview(getUploads, getProject) {
	// useCall keeps the last answer while it loads and when the connection drops, so copies are
	// shown only for the project they were looked up in.
	let askedProject = null;
	const answeredProject = shallowRef(null);
	const request = useCall({
		url: "/api/v2/method/wikify.api.imports.preview_uploads",
		method: "GET",
		immediate: false,
		onSuccess: () => (answeredProject.value = askedProject),
	});
	const files = computed(() => {
		const found = request.data?.files || {};
		if (answeredProject.value === getProject()) return found;
		return Object.fromEntries(
			Object.entries(found).map(([name, { pages }]) => [name, { pages }])
		);
	});
	const copies = computed(() => getUploads().flatMap((name) => files.value[name]?.copy || []));

	watch([() => getUploads().join(), getProject], () => {
		const uploads = getUploads();
		if (!uploads.length) return;
		askedProject = getProject();
		// A newer request aborts this one. After a failure the rows show no pages and no copies.
		request.submit({ files: uploads, project: askedProject }).catch(() => {});
	});

	/** Resolves when the preview of the current uploads has arrived or failed. */
	async function settled() {
		await nextTick();
		await until(() => request.loading).toBe(false);
	}

	return { files, copies, settled, loading: computed(() => request.loading) };
}

import { computed, reactive, shallowRef, watch } from "vue";
import { useIntervalFn } from "@vueuse/core";
import { useCall } from "frappe-ui";

/** What a waiting or stopped import still has to do. `imp` returns the import, or nothing yet. */
export function useRemainingWork(importName, imp) {
	const stopped = computed(() => imp()?.status === "Failed");
	const queued = computed(() => imp()?.status === "Processing" && !imp().started_at);

	const work = useCall({
		url: "/api/v2/method/wikify.api.imports.get_remaining_work",
		method: "GET",
		params: () => ({ import_name: importName }),
		immediate: false,
	});
	// useCall drops its data when the server answers with an error, and the wait has to go on.
	const known = shallowRef(null);
	watch(
		() => work.data,
		(data) => data && (known.value = data)
	);
	watch(
		[stopped, queued],
		() => {
			if (stopped.value || queued.value) work.reload();
		},
		{ immediate: true }
	);

	// The job of a cancelled import still ends its open reads, and the server refuses a retry until then.
	const isStopping = computed(() => stopped.value && Boolean(known.value?.is_stopping));
	const poll = useIntervalFn(() => !work.loading && work.reload(), 5_000, { immediate: false });
	watch(
		() => queued.value || isStopping.value,
		(waits) => (waits ? poll.resume() : poll.pause()),
		{ immediate: true }
	);

	return reactive({
		isStopping,
		pages: computed(() => known.value?.pages),
		jobsAhead: computed(() => known.value?.jobs_ahead),
	});
}

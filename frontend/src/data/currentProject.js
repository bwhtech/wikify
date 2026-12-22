// The project the page on screen belongs to, as { name, label }, for the command palette's actions.
import { computed, onScopeDispose, shallowRef } from "vue";

const page = shallowRef(null);

export const currentProject = computed(() => page.value?.() || null);

export function useCurrentProject(read) {
	page.value = read;
	// The next page is set up before this one goes, so it may already have taken over.
	onScopeDispose(() => {
		if (page.value === read) page.value = null;
	});
}

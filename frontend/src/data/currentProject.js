// The project the user is in, for the command palette's project actions
import { ref } from "vue";

export const currentProject = ref(null); // { name, label }

export function setProject(project) {
	currentProject.value = project || null;
}

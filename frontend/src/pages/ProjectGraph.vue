<script setup>
/**
 * Project-scope graph route (0.5 Slice 28): /project/:name/graph — every document in
 * the project with its section subgraph; each document's cluster gets its own color. Clicking a section deep-links into its import's Tree
 * tab; clicking a document node opens that import.
 */
import { useRouter } from "vue-router";
import { Button, useDoc, useList } from "frappe-ui";
import AppPageHeader from "@/components/AppPageHeader.vue";
import GraphView from "@/components/GraphView.vue";
import { useCurrentProject } from "@/data/currentProject";
import { useCurrentView } from "@/data/currentView";

const props = defineProps({
	name: { type: String, required: true },
});

const router = useRouter();
const project = useDoc({ doctype: "Wikify Project", name: props.name });
useCurrentView(() => ({ project: props.name }));
useCurrentProject(() => ({ name: props.name, label: project.doc?.project_name || props.name }));

// Section/document node ids are Source Document-side; navigation needs the Import.
const imports = useList({
	doctype: "Wikify Import",
	fields: ["name", "source_document"],
	filters: { project: props.name },
	limit: 500,
	auto: true,
});

function importFor(sourceDocument) {
	return (imports.data || []).find((i) => i.source_document === sourceDocument)?.name;
}

function onSelect(node) {
	const imp = importFor(node.kind === "section" ? node.doc : node.id);
	if (!imp) return;
	if (node.kind === "section") {
		router.push({
			name: "ImportDetail",
			params: { name: imp, tab: "wiki" },
			query: node.wiki_document ? { page: node.wiki_document } : {},
		});
	} else {
		router.push({ name: "ImportDetail", params: { name: imp } });
	}
}
</script>

<template>
	<div class="flex h-full flex-col">
		<AppPageHeader>
			<div class="flex min-w-0 items-center gap-3">
				<Button
					variant="ghost"
					icon="lucide-arrow-left"
					label="Back to project"
					tooltip="Back to project"
					:route="{ name: 'ProjectDetail', params: { name: props.name } }"
				/>
				<RouterLink
					:to="{ name: 'ProjectDetail', params: { name: props.name } }"
					class="truncate text-base text-ink-gray-5 hover:text-ink-gray-7"
					>{{ project.doc?.project_name || props.name }}
					<span class="text-ink-gray-4" aria-hidden="true">/</span></RouterLink
				>
				<h1 class="shrink-0 text-md text-ink-gray-9">Graph</h1>
			</div>
		</AppPageHeader>

		<div class="min-h-0 flex-1">
			<GraphView
				:url="'/api/v2/method/wikify.api.graph.get_project_graph'"
				:params="{ project: props.name }"
				@select="onSelect"
			/>
		</div>
	</div>
</template>

// A finger gets 40px of each one, but a phone header has no room to draw it that large.
export const HEADER_ICON_CLASS = "relative touch:size-8 touch:after:absolute touch:after:-inset-1";

// A labelled header action shrinks to an icon-only button on phones — header rows run
// out of width long before the label stops being useful, and PageHeader never wraps.
// `label` keeps the action named for screen readers, the tooltip for pointer users.
export function actionButtonProps(compact, icon, label) {
	if (compact) return { icon, label, tooltip: label, class: HEADER_ICON_CLASS };
	return { iconLeft: icon, label };
}

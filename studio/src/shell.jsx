import { AudioLines } from "lucide-react";
import { useWorkspaceLayout } from "./workspace-layout";

export function Brand({ title, children }) {
  return (
    <div className="topbar-brand">
      <span className="brand-mark" title="Vibekara Studio">
        <AudioLines size={16} />
        Vibekara Studio
      </span>
      <h1 className="topbar-title" title={title}>
        {title}
      </h1>
      {children}
    </div>
  );
}

export function SplitWorkspace({
  code = false,
  open = true,
  monitor,
  children,
}) {
  const layout = useWorkspaceLayout(code);
  return (
    <main
      ref={layout.workspace}
      className="workspace"
      data-code={code}
      data-wide={layout.wide}
      data-panel-open={open}
      style={{
        "--first-width": layout.width + "px",
      }}
    >
      <div className="monitor-column">{monitor}</div>
      {layout.wide && open && (
        <div
          className="workspace-resizer"
          role="separator"
          aria-label="调整画面与编辑区宽度"
          aria-orientation="vertical"
          aria-valuemin={layout.min}
          aria-valuemax={layout.max}
          aria-valuenow={layout.width}
          tabIndex={0}
          {...layout.separator}
        />
      )}
      <aside className="editor-panel" hidden={!open}>
        {children}
      </aside>
    </main>
  );
}

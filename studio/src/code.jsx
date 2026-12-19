import { useEffect, useRef } from "react";
import { basicSetup } from "codemirror";
import { EditorView } from "@codemirror/view";
import { python } from "@codemirror/lang-python";
import { oneDark } from "@codemirror/theme-one-dark";

export function Code({ source, change }) {
  const host = useRef();
  const onChange = useRef();
  onChange.current = change;
  useEffect(() => {
    const view = new EditorView({
      parent: host.current,
      doc: source,
      extensions: [
        basicSetup,
        python(),
        oneDark,
        EditorView.contentAttributes.of({ "aria-label": "模板代码" }),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) onChange.current(update.state.doc.toString());
        }),
      ],
    });
    return () => view.destroy();
  }, []);
  return <div id="source" ref={host} />;
}

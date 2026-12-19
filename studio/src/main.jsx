import { createRoot } from "react-dom/client";
import Workspace from "studio-workspace";
import "./style.css";
import "./timeline.css";
import "./workbench.css";

createRoot(document.querySelector("#root")).render(<Workspace />);

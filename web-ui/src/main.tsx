import { render } from "solid-js/web";
import "./styles/tokens.css";
import "./styles/workspace.css";
import "./styles/composer.css";
import { App } from "./App";

const root = document.getElementById("root");
if (root) {
  render(() => <App />, root);
}

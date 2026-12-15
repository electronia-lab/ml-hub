import React from "react";
import { createRoot } from "react-dom/client";
import App from "./App.jsx";
import "./styles.css";
import { applyTheme, initialTheme } from "./theme.js";

// Appliqué avant le premier rendu pour éviter un flash du mauvais thème.
applyTheme(initialTheme());

createRoot(document.getElementById("root")).render(<App />);

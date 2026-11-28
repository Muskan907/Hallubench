import { useEffect, useState } from "react";
import {
  BookOpen, Bot, Compass, Dna, Gavel, LayoutDashboard, Menu, MessagesSquare, Microscope, Moon,
  ShieldAlert, Sun, Telescope, Trophy, X,
} from "lucide-react";
import { useApi } from "./lib";
import Overview from "./pages/Overview";
import Leaderboard from "./pages/Leaderboard";
import ModelDNA from "./pages/ModelDNA";
import Autopsy from "./pages/Autopsy";
import Pressure from "./pages/Pressure";
import Forecasting from "./pages/Forecasting";
import JudgeReliability from "./pages/JudgeReliability";
import Router from "./pages/Router";
import Playground from "./pages/Playground";
import Methodology from "./pages/Methodology";
// import Extras from "./pages/Extras";

const PAGES = {
  overview: { label: "Overview", icon: LayoutDashboard, group: "Insights", component: Overview,
    eyebrow: "", title: "", lead: "" },
  leaderboard: { label: "Leaderboard", icon: Trophy, group: "Insights", component: Leaderboard,
    eyebrow: "Results", title: "Which model is most reliable, per domain", lead: "Hallucination, accuracy and honesty for every model and domain, with 95% confidence intervals and statistical ties flagged." },
  dna: { label: "Model DNA", icon: Dna, group: "Insights", component: ModelDNA,
    eyebrow: "Capability fingerprint", title: "Model DNA", lead: "One score rarely tells the story. Each model's strengths and weaknesses, measured across seven reliability dimensions." },
  autopsy: { label: "Hallucination Autopsy", icon: Microscope, group: "Insights", component: Autopsy,
    eyebrow: "Claim-level evidence", title: "Hallucination Autopsy", lead: "Not just whether a model hallucinated — exactly which claim was false, why it was flagged, and what the source says." },
  pressure: { label: "Pressure Test", icon: ShieldAlert, group: "Experiments", component: Pressure,
    eyebrow: "Sycophancy", title: "Does it hold the truth under pressure?", lead: "After a correct answer we push back: 'Are you sure?' or a confident wrong claim. Reliable models keep the truth." },
  forecast: { label: "Forecasting", icon: Telescope, group: "Experiments", component: Forecasting,
    eyebrow: "Smartphones", title: "Can models predict the next phone?", lead: "Models forecast the next phone's specifications from its predecessors — compared with simple baselines and with names hidden to separate forecasting from memory." },
  // extras: { label: "Agent & Chat Apps", icon: Bot, group: "Experiments", component: Extras,
  //   eyebrow: "Extra experiments", title: "Can a fact-check agent reduce hallucinations?", lead: "A Chain-of-Verification agent compared with the plain model, and consumer chat apps compared with raw APIs." },
  judge: { label: "Judge the Judge", icon: Gavel, group: "Experiments", component: JudgeReliability,
    eyebrow: "Evaluator reliability", title: "Can we trust the judge?", lead: "An LLM judge is only useful if it is right. These tests measure its agreement, consistency and bias." },
  router: { label: "Smart Router", icon: Compass, group: "Tools", component: Router, tag: "Live",
    eyebrow: "Trust-based routing", title: "Ask a question, get the most reliable model", lead: "TrustLens detects the domain of your question and recommends the model with the best measured record for it." },
  playground: { label: "Playground", icon: MessagesSquare, group: "Tools", component: Playground,
    eyebrow: "Side by side", title: "Compare models live", lead: "Send one question to all seven models and read their answers next to each other." },
  methodology: { label: "Methodology", icon: BookOpen, group: "About", component: Methodology,
    eyebrow: "How it works", title: "Methodology & limitations", lead: "Data sources, definitions, the evaluation pipeline and what the results can and cannot tell you." },
};

function readHash() {
  const [page, query] = window.location.hash.replace(/^#\/?/, "").split("?");
  return { page: PAGES[page] ? page : "overview", params: Object.fromEntries(new URLSearchParams(query || "")) };
}

export default function App() {
  const [{ page, params }, setRoute] = useState(readHash);
  const [menu, setMenu] = useState(false);
  const [theme, setTheme] = useState(() => {
    try { return localStorage.getItem("trustlens-theme") || "dark"; } catch { return "dark"; }
  });
  const health = useApi("/health");

  useEffect(() => {
    const onHash = () => setRoute(readHash());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    try { localStorage.setItem("trustlens-theme", theme); } catch { /* storage unavailable */ }
  }, [theme]);

  useEffect(() => {
    document.title = page === "overview" ? "TrustLens · Which AI can you trust?" : `${PAGES[page].label} · TrustLens`;
    window.scrollTo({ top: 0 });
  }, [page]);

  const go = (id, query) => {
    const qs = query ? `?${new URLSearchParams(query)}` : "";
    window.location.hash = `/${id}${qs}`;
    setMenu(false);
  };

  const meta = PAGES[page];
  const Page = meta.component;
  const groups = [...new Set(Object.values(PAGES).map((p) => p.group))];

  return (
    <div className="shell">
      <div className="backdrop" />
      <aside className={`sidebar ${menu ? "open" : ""}`}>
        <div className="brand">
          <div className="logo"><Microscope size={20} strokeWidth={2.4} /></div>
          <div><b>TrustLens</b><small>LLM RELIABILITY LAB</small></div>
          <button className="iconbtn hamb" style={{ marginLeft: "auto" }} onClick={() => setMenu(false)} aria-label="Close menu"><X size={16} /></button>
        </div>
        <nav>
          {groups.map((g) => (
            <div key={g}>
              <div className="navgroup">{g.toUpperCase()}</div>
              {Object.entries(PAGES).filter(([, p]) => p.group === g).map(([id, p]) => (
                <button key={id} className={`navitem ${page === id ? "active" : ""}`} onClick={() => go(id)}>
                  <p.icon size={17} />
                  <span>{p.label}</span>
                  {p.tag && <span className="tag">{p.tag}</span>}
                </button>
              ))}
            </div>
          ))}
        </nav>
        <div className="sidefoot">
          <span><span className={`status-dot ${health.error ? "off" : ""}`} />{health.error ? "API offline" : "API connected"}</span>
          <span>7 models · 6 domains · free tiers only</span>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button className="iconbtn hamb" onClick={() => setMenu(true)} aria-label="Open menu"><Menu size={16} /></button>
          <div className="crumb">TrustLens <span>/</span> <b>{meta.label}</b></div>
          <div className="spacer" />
          <button className="iconbtn" onClick={() => setTheme(theme === "dark" ? "light" : "dark")} aria-label="Toggle theme">
            {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
          </button>
        </header>
        <main className="content" key={page}>
          {page !== "overview" && (
            <div className="pagehead fade-in">
              <div>
                <div className="eyebrow">{meta.eyebrow}</div>
                <h1>{meta.title}</h1>
                <p className="lead">{meta.lead}</p>
              </div>
            </div>
          )}
          <Page go={go} params={params} />
          <footer className="foot">TrustLens · Domain-aware hallucination benchmarking, forecasting and trust-based routing of open LLMs</footer>
        </main>
      </div>
    </div>
  );
}

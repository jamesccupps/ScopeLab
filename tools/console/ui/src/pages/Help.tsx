import { BookOpen, ExternalLink } from "lucide-react";
import { pcPath, site } from "../api";
import { PageHead } from "../ui";

const DOCS = "https://github.com/jamesccupps/ScopeLab/blob/main/docs";

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div className="card">
      <div className="card-head"><h3>{title}</h3></div>
      <div className="card-body col small help">{children}</div>
    </div>
  );
}

function Doc({ page, children }: { page: string; children: React.ReactNode }) {
  return <a href={`${DOCS}/${page}`} target="_blank" rel="noreferrer">{children} <ExternalLink size={11} /></a>;
}

export default function Help() {
  const win = /^[A-Za-z]:/.test(site.hostDir);
  return (
    <>
      <PageHead title="Help" sub="How ScopeLab works and how to get things done. The full guide, with pictures, is in the docs folder and on GitHub.">
        <a className="btn" href={`${DOCS}/README.md`} target="_blank" rel="noreferrer"><BookOpen size={14} /> Full guide</a>
      </PageHead>

      <div className="grid g2">
        <Section title="What this is">
          <p>ScopeLab is your own security lab. In <a href="#/chat">Chat</a>, an AI model (local or cloud) works for you with real
            tools: Kali's scanners and analyzers, a web search, a workbench for writing and running code, and, if you installed
            them, Ghidra, a sandbox VM and a worker on your network. Everything it finds goes into the project's
            <a href="#/findings"> findings</a>, <a href="#/assets">assets</a> and <a href="#/files">files</a>, and every step is in the <a href="#/timeline">Timeline</a>.</p>
          <p>Work is organized in <b>projects</b> (one device, network, app or firmware each): pick one at the top left. Any chat
            and any model can pick up where another stopped.</p>
        </Section>

        <Section title="How it keeps you (and others) safe">
          <p><b>The scope.</b> The tools only touch targets listed on the <a href="#/targets">Targets</a> page. Anything else is refused
            by the tool server and blocked by the Kali containers' firewall, whatever a model or a command tries. Only you
            add targets; a model can ask (you get an Approve/Deny card).</p>
          <p><b>The audit log.</b> Every tool call is recorded in a hash-chained log the tools can't change (<a href="#/timeline">Timeline</a> &gt; verify).</p>
          <p><b>No scope needed</b> for offline work: files you add (captures, firmware, programs), research, and the workbench.</p>
          <p className="muted">Only test what you own or have written permission to test. <Doc page="safety.md">How the safety parts work</Doc></p>
        </Section>

        <Section title="Getting started">
          <ol>
            <li><b>A model.</b> <a href="#/models">Local models</a>: download one sized to your graphics card (one click). Or add an
              API key under <a href="#/settings">Models &amp; keys</a> for a cloud model (Claude, Gemini, GPT, ...).</li>
            <li><b>A target.</b> On <a href="#/targets">Targets</a>, add a device or network you own (e.g. 192.168.1.50).
              Not needed to analyze files.</li>
            <li><b>A chat.</b> In <a href="#/chat">Chat</a>, pick the model, keep the tool chips on, and say what you want:
              "find out what runs on 192.168.1.50", or attach a capture or firmware file.</li>
          </ol>
          <p><Doc page="first-project.md">A complete first project, step by step</Doc></p>
        </Section>

        <Section title="Chat tips">
          <p><b>Chips</b> under the message box choose the tools the model gets. Fewer chips leave more room in a local model's memory.</p>
          <p><b>Helpers</b>: a cloud lead can hand work to local models or coding agents; "Tools through helpers" lets a small
            local lead plan while helpers run the tools. The <i>helper</i> menu in the chat header picks who does the hand-offs
            (for example Claude Code on Opus 5, or Opus 5.5 through your API key); otherwise the model chooses.</p>
          <p><b>Workbench</b>: models write and run code there (Python, C, Node). Ask for a script, a parser, a chart.</p>
          <p><b>Flags and declines</b>: if a model refuses or its provider flags a request, the chat says why and you decide
            what's next (e.g. try another model). Nothing is re-routed by itself. The flag keeps what the model was doing when it
            was stopped, and offers to edit your message and try again.</p>
          <p><b>Editing a message</b>: hover over one of your messages and click the pencil to change it and send it again; what
            came after is folded away as a record that no model sees.</p>
          <p><Doc page="chat.md">More about chats, models and helpers</Doc></p>
        </Section>

        <Section title="Where things are">
          <p>The ScopeLab folder: <span className="mono">{pcPath("", "")}</span></p>
          <ul>
            <li><span className="mono">workspace{win ? "\\" : "/"}samples</span>: files you add (only analyzed, never run outside the sandbox)</li>
            <li><span className="mono">workspace{win ? "\\" : "/"}evidence</span>: tool output, per project</li>
            <li><span className="mono">workspace{win ? "\\" : "/"}reports</span>: exported reports</li>
            <li><span className="mono">scope{win ? "\\" : "/"}scope.yaml</span>: the targets (the Targets page edits it)</li>
            <li><span className="mono">.env</span>: settings and secrets (keep it private)</li>
          </ul>
        </Section>

        <Section title="Start, stop, update">
          {win ? (
            <p>In the ScopeLab folder (or the Start menu's <b>ScopeLab</b> folder): <b>Start ScopeLab</b>, <b>Stop ScopeLab</b>,
              <b> Update ScopeLab</b>, <b>Uninstall ScopeLab</b>. Updating keeps your settings, keys and data.</p>
          ) : (
            <p>In a terminal: <span className="mono">scopelab start</span>, <span className="mono">scopelab stop</span>,
              <span className="mono"> scopelab update</span>, <span className="mono">scopelab status</span>,
              <span className="mono"> scopelab uninstall</span>. Updating keeps your settings, keys and data.</p>
          )}
          <p><Doc page="updating.md">Updating, backups and moving to another computer</Doc></p>
        </Section>

        <Section title="When something's wrong">
          <ul>
            <li><b>A chat says "Tools unavailable"</b>: that part isn't running. Start ScopeLab again; for the LAN worker or
              sandbox, check the VM is running in Hyper-V Manager.</li>
            <li><b>"Not in scope"</b>: add the target on the Targets page (if you may test it). The firewall blocks it otherwise.</li>
            <li><b>A local model is very slow or stops mid-reply</b>: it may be too big for your graphics card (see its fit on
              <a href="#/models"> Local models</a>), or its thinking is set high; pick a smaller model or "thinking: low".</li>
            <li><b>Ollama isn't answering</b>: start it from the Start menu (Windows) or run <span className="mono">scopelab start</span> (Linux).</li>
          </ul>
          <p><Doc page="troubleshooting.md">Troubleshooting and FAQ</Doc></p>
        </Section>
      </div>
    </>
  );
}

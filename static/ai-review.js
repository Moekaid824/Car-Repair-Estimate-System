// Render a small Markdown subset using text nodes, never untrusted HTML.
function renderAiReview(container, review) {
  container.replaceChildren();
  let list = null;
  function inline(parent, text) {
    const pattern = /\*\*([^*]+)\*\*|__([^_]+)__/g;
    let last = 0;
    for (const match of text.matchAll(pattern)) {
      parent.appendChild(document.createTextNode(text.slice(last, match.index)));
      const strong = document.createElement("strong");
      strong.textContent = match[1] || match[2];
      parent.appendChild(strong);
      last = match.index + match[0].length;
    }
    parent.appendChild(document.createTextNode(text.slice(last)));
  }
  for (const raw of String(review || "No review returned.").split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) { list = null; continue; }
    const heading = line.match(/^#{1,6}\s+(.+)$/);
    const bullet = line.match(/^[-*+]\s+(.+)$/);
    const numbered = line.match(/^\d+[.)]\s+(.+)$/);
    if (bullet || numbered) {
      const tag = bullet ? "UL" : "OL";
      if (!list || list.tagName !== tag) {
        list = document.createElement(tag.toLowerCase());
        if (numbered) list.start = Number.parseInt(line, 10);
        container.appendChild(list);
      }
      const item = document.createElement("li");
      inline(item, (bullet || numbered)[1]);
      list.appendChild(item);
      continue;
    }
    list = null;
    if (/^(?:-{3,}|\*{3,}|_{3,})$/.test(line)) {
      container.appendChild(document.createElement("hr"));
      continue;
    }
    const element = document.createElement(heading ? "h4" : "p");
    inline(element, heading ? heading[1] : line);
    container.appendChild(element);
  }
}

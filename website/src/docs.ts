import { Marked, TextRenderer } from 'marked';
import architecture from './data/docs/CLUSTER_SCALABILITY.md?raw';
import evidence from './data/docs/EVIDENCE.md?raw';
import macos from './data/docs/DESKTOP_APP_MACOS.md?raw';
import phone from './data/docs/ANDROID_SETUP.md?raw';
import risks from './data/docs/RESEARCH_AND_RISKS.md?raw';

const repository = 'https://github.com/Akshatrj/knights-kingdom/blob/main/';

interface DocPage {
  slug: string;
  title: string;
  description: string;
  source?: string;
  markdown: string;
}

interface DocGroup {
  label: string;
  pages: DocPage[];
}

export const docsGroups: DocGroup[] = [
  {
    label: 'Get started',
    pages: [
      {
        slug: '',
        title: 'Overview',
        description: 'Find the right guide for running Junkyard AI on your Mac or Android phone.',
        markdown: '',
      },
      {
        slug: 'quick-start',
        title: 'Quick start',
        description: 'Clone the repository and start the simulated dashboard on your Mac.',
        source: 'README.md',
        markdown: `
## Run the Mac demo

Install Git and Python 3.11 or later. Then run these commands in Terminal.

\`\`\`sh
git clone https://github.com/Akshatrj/knights-kingdom.git
cd knights-kingdom
make demo-mock
\`\`\`

Open [http://127.0.0.1:8090](http://127.0.0.1:8090). The dashboard shows simulated responses and data. Press **Control–C** in Terminal to stop the demo.

## Check the API

While the demo is running, open another Terminal window in the same repository and run:

\`\`\`sh
python3 -m edge.client --health
python3 -m edge.client --auth-check
\`\`\`

The demo stores its API key at \`~/.config/junkyard-edge/api-key\`. Keep that file private.

## Connect a phone

Use the [macOS app guide](/docs/macos) to set up Command Center, then follow the [Android phone setup guide](/docs/phone) for USB and Termux setup.
`,
      },
      {
        slug: 'macos',
        title: 'macOS app guide',
        description: 'Run Command Center from source, build the Apple silicon app and connect phones.',
        source: 'docs/DESKTOP_APP_MACOS.md',
        markdown: macos,
      },
    ],
  },
  {
    label: 'Devices',
    pages: [
      {
        slug: 'phone',
        title: 'Android phone setup',
        description: 'Check compatibility, connect a phone over USB, and prepare Termux for a model that fits.',
        source: 'docs/ANDROID_SETUP.md',
        markdown: phone,
      },
      {
        slug: 'cluster',
        title: 'Cluster scalability',
        description: 'Understand device discovery, ADB provisioning, routing and hardware limits.',
        source: 'docs/CLUSTER_SCALABILITY.md',
        markdown: architecture,
      },
    ],
  },
  {
    label: 'Reference',
    pages: [
      {
        slug: 'research',
        title: 'Research and risks',
        description: 'Review model provenance and decisions from the original hardware prototype.',
        source: 'docs/RESEARCH_AND_RISKS.md',
        markdown: risks,
      },
      {
        slug: 'evidence',
        title: 'Evidence and telemetry',
        description: 'See which Flight Recorder and benchmark results came from hardware or simulation.',
        source: 'docs/EVIDENCE.md',
        markdown: evidence,
      },
    ],
  },
];

export const docsPages = docsGroups.flatMap(({ pages }) => pages);
export const docsHref = (slug: string) => slug ? `/docs/${slug}` : '/docs';
export const sourceHref = (source: string) => new URL(source, repository).href;

export interface DocHeading {
  id: string;
  title: string;
  depth: number;
}

const htmlEntities: Record<string, string> = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' };
const escapeHtml = (value: string) => value.replace(/[&<>"]/g, char => htmlEntities[char]);

function resolveLink(href: string, source: string) {
  if (href.startsWith('#') || /^\/(?!\/)/.test(href)) return href;

  try {
    const url = new URL(href, sourceHref(source));
    if (!['https:', 'http:', 'mailto:'].includes(url.protocol)) return '';
    const localDoc = docsPages.find(page => page.source && sourceHref(page.source) === url.origin + url.pathname);
    return localDoc ? docsHref(localDoc.slug) + url.hash : url.href;
  } catch {
    return '';
  }
}

export function renderDoc(page: DocPage) {
  const headings: DocHeading[] = [];
  const usedIds = new Set<string>();
  const markdown = new Marked({
    renderer: {
      heading({ depth, tokens }) {
        if (depth === 1) return '';
        const title = this.parser.parseInline(tokens, new TextRenderer());
        const slug = title.toLowerCase().trim().replace(/[^a-z0-9\s-]/g, '').replace(/\s+/g, '-').replace(/-+/g, '-') || 'section';
        let id = slug;
        for (let suffix = 2; usedIds.has(id); suffix += 1) id = `${slug}-${suffix}`;
        usedIds.add(id);
        if (depth <= 3) headings.push({ id, title, depth });
        const label = this.parser.parseInline(tokens);
        return `<h${depth} id="${id}"><a href="#${id}">${label}</a></h${depth}>`;
      },
      link({ href, tokens }) {
        const label = this.parser.parseInline(tokens);
        const destination = resolveLink(href, page.source ?? 'README.md');
        return destination ? `<a href="${escapeHtml(destination)}">${label}</a>` : label;
      },
      html({ text }) {
        return escapeHtml(text);
      },
    },
  });
  const html = markdown.parse(page.markdown.replaceAll('Junkyard Edge AI', 'Junkyard AI'), { async: false, gfm: true });
  return { headings, html };
}

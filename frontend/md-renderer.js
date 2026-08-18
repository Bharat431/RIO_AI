import React from 'react';
import { createRoot } from 'react-dom/client';
import Markdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import { Prism as SyntaxHighlighter } from 'react-syntax-highlighter';
import { oneDark, oneLight } from 'react-syntax-highlighter/dist/esm/styles/prism';

const _rendered = new Map();

function CodeBlock({ language, children, inline }) {
    if (inline || !language) {
        return <code>{children}</code>;
    }
    const style = document.body.classList.contains('light-mode') ? oneLight : oneDark;
    return (
        <SyntaxHighlighter
            style={style}
            language={language}
            PreTag="div"
            customStyle={{
                margin: '10px 0',
                borderRadius: '10px',
                fontSize: '13px',
                lineHeight: 1.6,
                overflowX: 'auto',
            }}
        >
            {String(children).replace(/\n$/, '')}
        </SyntaxHighlighter>
    );
}

function ChatMarkdown({ text }) {
    return (
        <Markdown
            remarkPlugins={[remarkGfm]}
            components={{
                code(props) {
                    const { className, children, node } = props;
                    const inline = props.inline || (node && node.position && /^`[^`\n]*`$/.test(String(children)));
                    const match = /language-([\w-]+)/.exec(className || '');
                    return (
                        <CodeBlock inline={inline} language={match ? match[1] : null}>
                            {children}
                        </CodeBlock>
                    );
                },
            }}
        >
            {text}
        </Markdown>
    );
}

window.renderMarkdown = (element, text) => {
    _rendered.set(element, text);
    let root = element._mdRoot;
    if (!root) {
        root = createRoot(element);
        element._mdRoot = root;
    }
    root.render(<ChatMarkdown text={text} />);
};

window.refreshMarkdown = () => {
    for (const [element, text] of _rendered.entries()) {
        window.renderMarkdown(element, text);
    }
};
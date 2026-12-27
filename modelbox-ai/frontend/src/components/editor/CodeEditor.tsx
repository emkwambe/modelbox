'use client';

/**
 * CodeEditor — Monaco-based editor for generated artifacts (SQL DDL, dbt
 * models, Cube.js schemas). Read-only by default; pass ``onChange`` to make it
 * editable. The editor is part of the application (`MonacoEditor`): opening a
 * file asks nothing of any host but the appliance.
 */

import dynamic from 'next/dynamic';

const Editor = dynamic(() => import('./MonacoEditor'), { ssr: false });

export interface CodeEditorProps {
  value: string;
  language?: string;
  height?: string | number;
  readOnly?: boolean;
  onChange?: (value: string) => void;
}

export default function CodeEditor({
  value,
  language = 'sql',
  height = '100%',
  readOnly = true,
  onChange,
}: CodeEditorProps) {
  return (
    <Editor
      height={height}
      language={language}
      value={value}
      onChange={(next) => onChange?.(next ?? '')}
      theme="vs-dark"
      options={{
        readOnly,
        minimap: { enabled: false },
        fontSize: 13,
        scrollBeyondLastLine: false,
        automaticLayout: true,
        wordWrap: 'on',
      }}
    />
  );
}

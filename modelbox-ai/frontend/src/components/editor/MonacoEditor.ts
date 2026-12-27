/**
 * The file viewer's editor, bundled with the application and served by the
 * appliance. `@monaco-editor/react` fetches Monaco from a public content
 * network unless it is given one, so it is given this one before it is used.
 *
 * Only the languages the exports use are registered, and only two workers: the
 * editor's own and the JSON one. Loaded in the browser only (`CodeEditor`),
 * because Monaco needs a window. The engagement journey (`e2e/`) opens the
 * viewer and fails on a request to any other host.
 */

import Editor, { loader } from '@monaco-editor/react';
import * as monaco from 'monaco-editor/editor';
import 'monaco-editor/features/register.all';
import 'monaco-editor/languages/definitions/html/register';
import 'monaco-editor/languages/definitions/javascript/register';
import 'monaco-editor/languages/definitions/markdown/register';
import 'monaco-editor/languages/definitions/sql/register';
import 'monaco-editor/languages/definitions/yaml/register';
import 'monaco-editor/languages/features/json/register';

self.MonacoEnvironment = {
  getWorker(_moduleId, label) {
    return label === 'json'
      ? new Worker(new URL('monaco-editor/languages/features/json/json.worker', import.meta.url))
      : new Worker(new URL('monaco-editor/editor/editor.worker', import.meta.url));
  },
};

loader.config({ monaco });

export default Editor;

export type SearchMode = "code" | "files" | "symbols";

export interface FileMatch {
  path: string;
  name: string;
}

export interface CodeMatch {
  file: string;
  line: number;
  content: string;
}

export interface SymbolMatch {
  file: string;
  line: number;
  symbol: string;
  kind: string;
}

export interface SearchResponse {
  mode: SearchMode;
  query: string;
  total: number;
  results: Array<FileMatch | CodeMatch | SymbolMatch>;
}

import { defineConfig } from 'astro/config';

// O repositório se chama "portifolio" (grafia do repo): o base precisa bater.
export default defineConfig({
  site: 'https://claitonfarias.github.io',
  base: '/portifolio',
  output: 'static',
  trailingSlash: 'always',
  build: { inlineStylesheets: 'always' },
});

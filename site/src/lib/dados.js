const CAMPOS_OBJETOS = ['classesJava', 'arquivosHtml', 'arquivosJs', 'relatorios', 'dashboards', 'procedures', 'funcoes', 'triggers', 'views'];

const numero = (v) => (typeof v === 'number' && Number.isFinite(v) && v >= 0 ? v : 0);

export function lerStats(bruto) {
  const b = bruto ?? {};
  return {
    clientes: numero(b.clientes),
    demandas: numero(b.demandas),
    ...Object.fromEntries(CAMPOS_OBJETOS.map((c) => [c, numero(b[c])])),
  };
}

export function lerStack(bruto) {
  const tecnologias = (Array.isArray(bruto?.tecnologias) ? bruto.tecnologias : [])
    .filter((t) => typeof t?.tecnologia === 'string' && t.tecnologia)
    .map((t) => ({ tecnologia: t.tecnologia, demandas: numero(t.demandas) }))
    .sort((a, b) => b.demandas - a.demandas);
  return { tecnologias };
}

export function lerLista(bruto) {
  return {
    itens: Array.isArray(bruto?.itens) ? bruto.itens : [],
  };
}

export const formatarNumero = (n) => new Intl.NumberFormat('pt-BR').format(n);

export const rotuloDemandas = (n) => `${formatarNumero(n)} ${n === 1 ? 'demanda' : 'demandas'}`;

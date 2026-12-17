import { test } from 'node:test';
import assert from 'node:assert/strict';
import { lerStats, lerStack, lerLista, formatarNumero, rotuloDemandas } from './dados.js';

test('lerStats tolera campos ausentes', () => {
  const s = lerStats({ clientes: 3, procedures: 7 });
  assert.equal(s.clientes, 3);
  assert.equal(s.procedures, 7);
  assert.equal(s.demandas, 0);
  assert.equal(s.views, 0);
  assert.equal(s.dashboards, 0);
});

test('lerStats lê todos os campos do contrato', () => {
  const contrato = { clientes: 1, demandas: 2, classesJava: 3, arquivosHtml: 4, arquivosJs: 5, relatorios: 6, dashboards: 11, procedures: 7, funcoes: 8, triggers: 9, views: 10 };
  assert.deepEqual(lerStats(contrato), contrato);
});

test('lerStats ignora campos fora do contrato', () => {
  const s = lerStats({ linhas: { java: 10 }, linhasCodigo: 4 });
  assert.equal('linhas' in s, false);
  assert.equal('linhasCodigo' in s, false);
});

test('lerStats tolera entrada nula e valores inválidos', () => {
  assert.equal(lerStats(null).clientes, 0);
  assert.equal(lerStats({ clientes: 'x' }).clientes, 0);
  assert.equal(lerStats({ views: -1 }).views, 0);
});

test('lerStack ordena por demandas desc e descarta itens inválidos', () => {
  const r = lerStack({ tecnologias: [{ tecnologia: 'A', demandas: 1 }, { tecnologia: 'B', demandas: 5 }, { demandas: 9 }] });
  assert.deepEqual(r.tecnologias.map((t) => t.tecnologia), ['B', 'A']);
});

test('lerLista devolve itens ou lista vazia', () => {
  assert.deepEqual(lerLista({}).itens, []);
  assert.deepEqual(lerLista({ itens: [1] }).itens, [1]);
});

test('formatarNumero usa separador pt-BR', () => {
  assert.equal(formatarNumero(1234567), '1.234.567');
});

test('rotuloDemandas usa singular para 1 e plural nos demais', () => {
  assert.equal(rotuloDemandas(1), '1 demanda');
  assert.equal(rotuloDemandas(0), '0 demandas');
  assert.equal(rotuloDemandas(1234), '1.234 demandas');
});

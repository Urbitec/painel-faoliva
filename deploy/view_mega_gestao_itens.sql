CREATE OR REPLACE VIEW VIEW_MEGA_GESTAO_ITENS AS
SELECT
    sl.fil_in_codigo                                            AS "Filial",
    fil.agn_st_fantasia                                         AS "Nome Filial",
    sl.proj_in_reduzido                                         AS "Projeto",
    proj.pro_st_descricao                                       AS "Descrição Projeto",
    sl.sol_in_numrm                                             AS "RM",
    isl.pro_in_codigo                                           AS "Codigo Item",
    pro.pro_st_descricao                                        AS "Descrição Item",
    isl.uni_st_unidade                                          AS "Un. Conv",
    isl.soi_re_quantidade                                       AS "Qt. Conv",
    TO_CHAR(sl.sol_dt_emissao,      'YYYY-MM-DD')               AS "Dt Solicitação",
    TO_CHAR(apr.dt_aprov_sol,       'YYYY-MM-DD')               AS "Dt Aprovação",
    TO_CHAR(isl.soi_dt_necessidade, 'YYYY-MM-DD')               AS "Dt Necessidade",

    isl.cot_in_codigo                                           AS "Cotação",

    -- sempre vazio com o filtro de hoje (só itens sem pedido). Fica aqui para,
    -- se a regra mudar para "até o pedido ser confirmado", bastar trocar o WHERE.
    ped.pdc_in_codigo                                           AS "Pedido de Compra",

    (SELECT MAX(up.gru_st_nome)
       FROM est_cotacoes ct
       JOIN glo_grupo_usuario up ON up.gru_in_codigo = ct.usu_in_comprador
      WHERE ct.org_in_codigo    = isl.org_in_codigo
        AND ct.ser_in_sequencia = isl.cot_ser_in_sequencia
        AND ct.cot_in_codigo    = isl.cot_in_codigo)            AS "Comprador",

    us.gru_st_nome                                              AS "Solicitante",
    isl.soi_st_especificacao                                    AS "Especificação",
    isl.soi_st_motivosolicitacao                                AS "Motivo",
    gr.gru_st_nome                                              AS "Grupo",

    isl.soi_in_codigo                                           AS "Seq",

    -- S = Suprimentos devolveu o item ("Pendência Compras") depois da aprovação final e não houve nova aprovação.
    -- O painel mostra esses itens como "Devolvido" (só os que ele já tinha; devolvido novo não entra).
    CASE WHEN apr.dt_devol > apr.dt_aprov_sol THEN 'S' END       AS "Devolvido"

FROM est_itenssoli isl

JOIN est_solicitacao sl
  ON  sl.org_in_codigo    = isl.org_in_codigo
  AND sl.ser_in_sequencia = isl.ser_in_sequencia
  AND sl.sol_in_codigo    = isl.sol_in_codigo

-- aprovação FINAL do item, valendo só se for depois da última alteração
--   A: "... Item aprovado para solicitação" (2º Nível sem estouro, ou aprovação de Estouro) ou "_Aprovação Pré-Cotação"
--   D: "Pendência Compras - ..." (Suprimentos devolveu o item): depois da aprovação, o item vem com Devolvido = S
--   X: "Alteração ... desconsider..." (aprovações anteriores caem: o item sai até ser aprovado de novo)
JOIN (
    SELECT o.org_in_codigo, o.ser_in_sequencia, o.sol_in_codigo, o.soi_in_codigo,
           MAX(CASE WHEN o.tipo = 'A' THEN o.soc_dt_emissao END) AS dt_aprov_sol,
           MAX(CASE WHEN o.tipo = 'D' THEN o.soc_dt_emissao END) AS dt_devol
    FROM (
        SELECT s.org_in_codigo, s.ser_in_sequencia, s.sol_in_codigo, s.soi_in_codigo, s.soc_dt_emissao,
               CASE
                 WHEN UPPER(s.soc_st_descricao) LIKE '\_APROVA%PR%COTA%' ESCAPE '\'
                   OR UPPER(s.soc_st_descricao) LIKE '%ITEM APROVADO PARA SOLICITA%'  THEN 'A'
                 WHEN UPPER(s.soc_st_descricao) LIKE 'PEND%NCIA COMPRAS%'            THEN 'D'
                 WHEN UPPER(s.soc_st_descricao) LIKE 'ALTERA%DESCONSIDER%'           THEN 'X'
               END AS tipo
        FROM est_itenssoliocor s
    ) o
    WHERE o.tipo IS NOT NULL
    GROUP BY o.org_in_codigo, o.ser_in_sequencia, o.sol_in_codigo, o.soi_in_codigo
    HAVING MAX(CASE WHEN o.tipo = 'A' THEN o.soc_dt_emissao END)
         > NVL(MAX(CASE WHEN o.tipo = 'X' THEN o.soc_dt_emissao END), DATE '1900-01-01')
) apr
  ON  apr.org_in_codigo    = isl.org_in_codigo
  AND apr.ser_in_sequencia = isl.ser_in_sequencia
  AND apr.sol_in_codigo    = isl.sol_in_codigo
  AND apr.soi_in_codigo    = isl.soi_in_codigo

-- pedido do item (o mais recente que não esteja cancelado)
LEFT JOIN (
    SELECT sp.org_in_codigo, sp.sol_ser_in_sequencia, sp.sol_in_codigo, sp.soi_in_codigo,
           MAX(sp.pdc_in_codigo) AS pdc_in_codigo
    FROM est_solicpedido sp
    JOIN est_itenspedcompra ipc
      ON  ipc.org_in_codigo    = sp.org_in_codigo
      AND ipc.ser_in_sequencia = sp.pdc_ser_in_sequencia
      AND ipc.pdc_in_codigo    = sp.pdc_in_codigo
      AND ipc.itp_in_sequencia = sp.itp_in_sequencia
    WHERE ipc.itp_st_situacao <> 'PC'
    GROUP BY sp.org_in_codigo, sp.sol_ser_in_sequencia, sp.sol_in_codigo, sp.soi_in_codigo
) ped
  ON  ped.org_in_codigo        = isl.org_in_codigo
  AND ped.sol_ser_in_sequencia = isl.ser_in_sequencia
  AND ped.sol_in_codigo        = isl.sol_in_codigo
  AND ped.soi_in_codigo        = isl.soi_in_codigo

LEFT JOIN glo_agentes       fil  ON fil.agn_in_codigo    = sl.fil_in_codigo
LEFT JOIN glo_projetos      proj ON proj.pro_in_reduzido = sl.proj_in_reduzido
LEFT JOIN est_produtos      pro  ON pro.pro_in_codigo    = isl.pro_in_codigo
-- o grupo tem chave composta (tabela / padrão / identificador / código)
LEFT JOIN est_grupos        gr   ON gr.gru_tab_in_codigo = pro.gru_tab_in_codigo
                                AND gr.gru_pad_in_codigo = pro.gru_pad_in_codigo
                                AND gr.gru_ide_st_codigo = pro.gru_ide_st_codigo
                                AND gr.gru_in_codigo     = pro.gru_in_codigo
LEFT JOIN glo_grupo_usuario us   ON us.gru_in_codigo     = isl.usu_in_solicitante

WHERE ped.pdc_in_codigo IS NULL                                  -- ainda sem pedido
  AND isl.org_in_codigo NOT IN (27, 28, 29, 30, 32, 33, 34, 6255, 98, 99, 100)
  AND isl.soi_dt_inclusao >= DATE '2025-01-01'                   -- corte: RM esquecida de anos atrás não entra
  AND NVL(isl.soi_re_qtbaixada, 0) < isl.soi_re_quantidade      -- item baixado (encerrado) na solicitação não entra
  -- item liberado para contrato ("Liberação do item. Contrato: ...") já foi atendido, a menos que a
  -- liberação tenha sido cancelada depois ("Cancelamento da liberação do item")
  AND NOT EXISTS (
        SELECT 1
          FROM est_itenssoliocor l
         WHERE l.org_in_codigo    = isl.org_in_codigo
           AND l.ser_in_sequencia = isl.ser_in_sequencia
           AND l.sol_in_codigo    = isl.sol_in_codigo
           AND l.soi_in_codigo    = isl.soi_in_codigo
           AND UPPER(l.soc_st_descricao) LIKE 'LIBERA%DO ITEM%CONTRATO%'
           AND NOT EXISTS (
                 SELECT 1
                   FROM est_itenssoliocor k
                  WHERE k.org_in_codigo    = l.org_in_codigo
                    AND k.ser_in_sequencia = l.ser_in_sequencia
                    AND k.sol_in_codigo    = l.sol_in_codigo
                    AND k.soi_in_codigo    = l.soi_in_codigo
                    AND UPPER(k.soc_st_descricao) LIKE 'CANCELAMENTO DA LIBERA%'
                    AND k.soc_dt_emissao  >= l.soc_dt_emissao)
      )
  -- cotação encerrada que gerou contrato (ou aditivo): item sem pedido nessa cotação virou contrato
  AND NOT EXISTS (
        SELECT 1
          FROM est_cotacontrato cc
          JOIN est_cotacoes ce
            ON  ce.org_in_codigo    = isl.org_in_codigo
            AND ce.ser_in_sequencia = isl.cot_ser_in_sequencia
            AND ce.cot_in_codigo    = isl.cot_in_codigo
         WHERE cc.cot_org_in_codigo = isl.org_in_codigo
           AND cc.cot_in_codigo     = isl.cot_in_codigo
           AND ce.cot_st_encerrado  = 'S'
      )
  -- item cancelado ou reprovado na solicitação não entra
  AND NOT EXISTS (
        SELECT 1
          FROM est_itenssoliocor c
         WHERE c.org_in_codigo    = isl.org_in_codigo
           AND c.ser_in_sequencia = isl.ser_in_sequencia
           AND c.sol_in_codigo    = isl.sol_in_codigo
           AND c.soi_in_codigo    = isl.soi_in_codigo
           AND (UPPER(c.soc_st_descricao) LIKE '\_CANCELAMENTO%' ESCAPE '\'
             OR UPPER(c.soc_st_descricao) LIKE 'REALIZADA A NÃO APROVA%'
             OR UPPER(c.soc_st_descricao) LIKE 'REALIZADA A NAO APROVA%')
      )
;

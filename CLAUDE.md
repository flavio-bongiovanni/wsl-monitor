# WSL2 Health Monitor - Lessons Learned

## Bugs encontrados e corrigidos

### 1. `$('#riskScore').remove` sem parenteses crashava silenciosamente
- **Problema**: `$('#riskScore').remove;` (sem `()`) nao executa nada, mas na segunda chamada do `updateDashboard`, o `circle.textContent = ''` ja tinha destruido o span, entao `$('#riskScore')` retornava `null` e `null.remove` causava um **TypeError silencioso** que matava toda a funcao antes de chegar nos charts e na tabela de processos.
- **Sintoma**: Cards de CPU/RAM atualizavam, mas graficos e tabela de processos ficavam zerados/vazios. Nenhum erro visivel na UI.
- **Licao**: Sempre usar try/catch ou verificar null ao manipular DOM dinamicamente. Erros em callbacks de WebSocket sao engolidos silenciosamente.

### 2. Spread operators aninhados com Chart.js
- **Problema**: `{...chartDefaults.scales, y: {...chartDefaults.scales.y, ticks: {...chartDefaults.scales.y.ticks, callback: v => v+'%'}}}` — deep spread nao funciona bem com Chart.js configs.
- **Solucao**: Usar uma factory function `makeChartOptions(yMin, yMax, tickCb)` que retorna configs limpas sem spread aninhado.
- **Licao**: Preferir factory functions ao inves de spread operators profundos para configs complexas.

### 3. Network rate absurdo na primeira leitura
- **Problema**: A primeira leitura de `/proc/net/dev` retornava bytes acumulados desde o boot, e a "taxa" calculada era gigabytes/s.
- **Solucao**: Checar `if _prev_net["time"] == 0` e retornar `{rx_rate: 0, tx_rate: 0}` na primeira leitura.
- **Licao**: Metricas baseadas em delta sempre precisam de um "warm-up" na primeira coleta.

### 4. `toFixed()` retorna string, nao numero
- **Problema**: `(v / 1024).toFixed(2)` retorna `"0.15"` (string), e Chart.js precisa de numeros.
- **Solucao**: Usar `+(v / 1024).toFixed(2)` ou `Number(...)` para converter de volta.
- **Licao**: Sempre lembrar que `toFixed()` retorna string em JavaScript.

## Dicas de debug para apps WebSocket + Chart.js

- Adicionar um `<div>` de debug temporario na pagina e exibir dados nele e mais rapido que tentar acessar o console do DevTools remotamente.
- Se cards simples atualizam mas charts nao, o erro esta **entre** os dois blocos no codigo — checar o bloco intermediario.
- Chart.js precisa de `maintainAspectRatio: false` + container com altura fixa para renderizar corretamente.

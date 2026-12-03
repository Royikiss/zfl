---
name: vibecoding-driven-dev
description: 按"规格→建模→场景→测试→实现"推进 AI 编码（SDD/DDD/BDD/TDD）。项目 AGENTS.md 指定该开发方式时，或用户要求先写规格、按 TDD/BDD/DDD 开发时使用。
source: https://github.com/dacj4n/vibecoding-driven-dev (精简版)
---

# Vibecoding-Driven Development

## 选择流程
以项目根 `AGENTS.md` 中 `vibecode` 区块指定的档位为准；没有指定时按复杂度选择，并告诉用户你选了哪档。

| 档位 | 适用 | 阶段顺序 |
|------|------|----------|
| lite | 脚本、单一功能 | sdd → tdd → implement |
| standard | 业务功能模块 | sdd → bdd → tdd → implement |
| full | 多模块、复杂业务规则 | sdd → ddd → bdd → tdd → implement |

每个阶段读对应目录的 `GUIDE.md`；需要完整格式时再读同目录的 `template.md`。只读当前阶段的文件。

## 硬规则
1. 没有规格不写代码。
2. 一次只做一个任务。只实现规格里写的，不加功能，不为"以后"预留扩展。
3. 先写测试，并确认测试失败（Red），再写实现。
4. 测试不过不开始下一个任务。同一任务修 3 次仍失败 → 拆小；拆小后仍失败 → 回到 sdd 修规格。
5. 每个阶段的检查清单全部通过后再进入下一阶段。需求不清楚时问用户，不要自己假设。

## 产出物位置
放在 `docs/vibe/<feature>/` 下：`spec.md`（sdd）、`domain.md`（ddd）、`<feature>.feature`（bdd）、`tests.md`（tdd 测试清单）。测试代码放在项目已有的测试目录。

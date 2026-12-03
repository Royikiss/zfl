# BDD：行为场景（行为是什么）

用 Given-When-Then 把每条 FR/AC 写成可执行的场景，使用业务语言。

## 规则
- 每个 FR 至少写：正常、异常、边界三个场景。
- Given = 初始状态，When = 一个动作，Then = 可观察的结果；需要补充时用 And / But。
- 一个场景只验证一个行为。多组输入用 Scenario Outline + Examples。
- 用术语表（如果有）里的词，不写 UI 选择器或函数名。

## 示例
```gherkin
Feature: 待办事项
  Scenario: 创建成功
    Given 待办列表为空
    When 用户创建标题为"买牛奶"、优先级为高的待办
    Then 列表中出现"买牛奶"，优先级为高

  Scenario: 空标题被拒绝
    Given 待办列表为空
    When 用户创建标题为空的待办
    Then 提示"标题不能为空"
    And 列表不变
```
完整格式见 `template.md`。

## 检查
- [ ] 每个 FR 都有正常、异常、边界场景
- [ ] 每个 AC 至少被一个场景覆盖
- [ ] 场景只用业务语言

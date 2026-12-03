Feature: <功能>
  As a <角色>
  I want <目标>
  So that <收益>

  Scenario: <正常>
    Given <初始状态>
    When <动作>
    Then <结果>

  Scenario: <异常>
    Given <初始状态>
    When <错误动作>
    Then <错误提示 / 状态不变>

  Scenario: <边界：空数据 / 上限>
    Given <边界状态>
    When <动作>
    Then <结果>

  Scenario Outline: <多组输入>
    Given <初始状态>
    When 输入 <input>
    Then 得到 <output>

    Examples:
      | input | output |
      |       |        |

---
name: clear-explain
description: 読みづらい説明を避け、認知負荷が低い明確な説明を提供する。
---

# Clear Explain

## ソースコードについて書くときに、日本語に翻訳しないでください。

- X: この処理の呼び出し元で渡している値は、~
- O: 呼び出し元の parent_process においてこの処理 process に渡されている値 some_value は、~
- X: 失敗します。
- O: IllegalException で失敗します。

必要に応じて値または役割を具体化してください。

- X: 画像編集APIに対して不正なパラメータを渡すと~
- O: 画像編集API　/image/edit に対して、パラメータとして本来 { "image": "example.png", "edit": "（編集内容ID、例えば["crop", "resize", "rotate"]" } を渡すべきところに、 { "image": 1 } を渡すと~
- not best: function1 に 0 が渡されると Exception が発生します。
- best: 第一計算処理の関数 function1 に 引数として 0 が渡されると Exception で失敗します。


必要に応じて引用してください。
- not best: IllegalException が発生します。
- best: ここでaaaにより IllegalException が発生します。 (/xxx/yyy.ts:25)
  ```
  xxx()
  yyy() // <- aaa している
  ```

## 抽象と具体を細かく行き来してください。

- 抽象的な説明だけで終わらず、具体例やソースコードを用いて説明を補強してください。
  - 実例・一例を利用してください。
- 具体的な説明だけで終わらず、抽象的な概念や原則に結びつけて説明してください。
  - 何のためにそれをするのか、誰・どんなモノが関与しているのかを明確にしてください。
- 全体を構造化して説明してください。

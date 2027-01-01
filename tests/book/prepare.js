/** @type {NonNullable<Window["websandbox"]>} */
const rustBook = window.websandbox ??= {};
rustBook.prepare = () => ({
  prefix: "fn main() -> Result<(), Box<dyn std::error::Error>> {",
  suffix: "Ok(())\n}",
});

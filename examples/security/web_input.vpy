module web_example

fn render(user_input: Untrusted[String]) -> Untrusted[String]:
    let escaped = html_escape(user_input)
    html_sink(escaped)
    return user_input

use clumsy_nn::DiscreteAction;
use clumsy_tensor::Tensor;

clumsy_nn::discrete_actions! { enum Step { Hold, Advance } }

#[derive(serde::Deserialize)]
struct Choice {
    index: u32,
}

#[unsafe(no_mangle)]
pub extern "C" fn answer(n: u32) -> u32 {
    let choice: Choice = serde_json::from_str(r#"{"index":1}"#).unwrap();
    let step = Step::from_logit(choice.index).unwrap();
    // This CPU reduction needs no external events or browser callbacks.
    let values = Tensor::from_slice(&[n as f32, step.to_logit() as f32], &[2]).unwrap();
    let sum = clumsy_runtime::block_on(values.sum(.., false)).unwrap();
    sum.get::<f32>(&[]).unwrap() as u32
}

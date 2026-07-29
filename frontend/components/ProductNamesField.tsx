"use client";

export const MAX_CAMPAIGN_PRODUCTS = 3;


type Props = {
  values: string[];
  onChange: (values: string[]) => void;
};


export default function ProductNamesField({ values, onChange }: Props) {
  const productValues = values.length > 0 ? values : [""];

  function updateAt(index: number, value: string) {
    onChange(productValues.map((current, position) => (position === index ? value : current)));
  }

  function addProduct() {
    if (productValues.length >= MAX_CAMPAIGN_PRODUCTS) return;
    onChange([...productValues, ""]);
  }

  function removeAt(index: number) {
    if (productValues.length <= 1) return;
    onChange(productValues.filter((_current, position) => position !== index));
  }

  return (
    <div className="field field-wide">
      <span>평가 제품</span>
      <div className="product-name-list">
        {productValues.map((value, index) => (
          <div className="product-name-row" key={index}>
            <span className="product-name-alias">product{index + 1}</span>
            <input
              required
              placeholder={index === 0 ? "예: Orange Carrot Serum" : "예: Orange Carrot Cream"}
              value={value}
              onChange={(event) => updateAt(index, event.target.value)}
              aria-label={`평가 제품 ${index + 1}`}
            />
            {productValues.length > 1 && (
              <button
                className="button button-ghost button-small"
                type="button"
                onClick={() => removeAt(index)}
                aria-label={`평가 제품 ${index + 1} 삭제`}
              >
                삭제
              </button>
            )}
          </div>
        ))}
      </div>
      {productValues.length < MAX_CAMPAIGN_PRODUCTS && (
        <button className="text-button product-name-add" type="button" onClick={addProduct}>
          제품 추가
        </button>
      )}
      <small>
        입력 순서대로 product1, product2, product3에 연결됩니다. 같은 캠페인에서 평가할 제품만 1~3개 입력하세요.
      </small>
    </div>
  );
}

type Product = { price: number };

export function calculateTotal(products: Product[]): number {
    return products.reduce((acc, product) => acc + product.price, 0);
}

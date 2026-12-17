export async function prices(x) {
    return x.map(x => x.price);
}

const amounts = async function (x) {
    return x.map(item => item.price);
};

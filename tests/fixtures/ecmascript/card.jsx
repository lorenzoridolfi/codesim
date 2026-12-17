export const Card = ({item}) => <Label title={item.name} />;

export class View extends Component {
    a = () => 1;
    b = this.a();
    get title() { return this.props.title; }
    render() { return <Card item={this.props.item} />; }
}
